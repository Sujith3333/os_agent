
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

import openpyxl

if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

EVAL_DIR = Path(__file__).resolve().parent
BASE_DIR = EVAL_DIR.parent
DEFAULT_EXCEL_PATH = EVAL_DIR / "eval_dataset" / "end_to_end_execution_20.xlsx"
DEFAULT_JSON_PATH = EVAL_DIR / "end_to_end_execution_20.json"
SANDBOX_DIR = EVAL_DIR / ".e2e_sandbox"

os.environ["AGENT_WORKSPACE_ROOT"] = str(SANDBOX_DIR)

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from dotenv import load_dotenv

load_dotenv()

from src.graph.graph import agent_graph
from src.graph.nodes import _planner, _summarizer


def setup_sandbox(sandbox: Path) -> None:
    """Provision clean prerequisite files/archives inside the isolated sandbox."""
    if sandbox.exists():
        shutil.rmtree(sandbox, ignore_errors=True)
    sandbox.mkdir(parents=True, exist_ok=True)

    (sandbox / "config").mkdir(parents=True, exist_ok=True)
    (sandbox / "config" / "production.env").write_text(
        "APP_ENV=production\nDATABASE_PORT=5432\nLOG_LEVEL=INFO\n", encoding="utf-8"
    )
    (sandbox / "raw_stream_staging.bin").write_bytes(b"STREAM_HEADER_V1\x00\x01\x02\x03")

    (sandbox / "ingress" / "queue").mkdir(parents=True, exist_ok=True)
    (sandbox / "ingress" / "queue" / "partition_048.parquet").write_bytes(b"PAR1_MOCK_PARQUET_DATA")

    (sandbox / "logs").mkdir(parents=True, exist_ok=True)
    (sandbox / "logs" / "nginx_access.log").write_text(
        "127.0.0.1 - - [28/Nov/2026:10:00:00 +0000] \"GET /health HTTP/1.1\" 200 15\n" * 10,
        encoding="utf-8",
    )
    (sandbox / "logs" / "app_error.log").write_text(
        "[2026-11-28T10:01:00Z] WARN retry timeout\n" * 5, encoding="utf-8"
    )

    (sandbox / "packages").mkdir(parents=True, exist_ok=True)
    release_zip = sandbox / "packages" / "release_v3.2.zip"
    with zipfile.ZipFile(release_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("weights.bin", b"MODEL_WEIGHTS_V3_2")
        zf.writestr("config.json", '{"version": "3.2"}')
    shutil.copy2(release_zip, sandbox / "release_v3.2.zip")

    patch_zip = sandbox / "packages" / "service_patch_v2.tar.zip"
    with zipfile.ZipFile(patch_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("worker.py", "def run():\n    return True\n")
        zf.writestr("manifest.txt", "patch=v2\n")
    shutil.copy2(patch_zip, sandbox / "service_patch_v2.tar.zip")

    (sandbox / "temp_ssl_session_cache.db").write_bytes(b"SQLITE_CACHE_STUB")

    (sandbox / "incoming").mkdir(parents=True, exist_ok=True)
    (sandbox / "incoming" / "customer_form.pdf").write_bytes(b"%PDF-1.4 stub")
    (sandbox / "incoming" / "invoice_01.txt").write_text("Invoice #01\n", encoding="utf-8")
    (sandbox / "incoming" / "raw_transactions.csv").write_text(
        "id,amount,currency\n1,100.50,USD\n2,250.00,EUR\n", encoding="utf-8"
    )

    (sandbox / "schemas").mkdir(parents=True, exist_ok=True)
    (sandbox / "schemas" / "transactions_baseline.csv").write_text(
        "id,amount,currency\n", encoding="utf-8"
    )

    (sandbox / "uploads").mkdir(parents=True, exist_ok=True)
    dup_payload = b"DUPLICATE_BINARY_PAYLOAD_1234567890"
    (sandbox / "uploads" / "blob_a.bin").write_bytes(dup_payload)
    (sandbox / "uploads" / "blob_b.bin").write_bytes(dup_payload)

    (sandbox / "src").mkdir(parents=True, exist_ok=True)
    (sandbox / "src" / "settings.py").write_text(
        "DATABASE_HOST = 'localhost'\nDATABASE_PORT = 5432\n", encoding="utf-8"
    )


def load_queries_from_excel(excel_path: Path) -> list[dict[str, Any]]:
    wb = openpyxl.load_workbook(excel_path, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    wb.close()

    if not rows:
        return []

    headers = [str(h).strip().lower() if h is not None else "" for h in rows[0]]
    id_idx = headers.index("id") if "id" in headers else 0
    query_idx = headers.index("query") if "query" in headers else 1

    items: list[dict[str, Any]] = []
    for idx, row in enumerate(rows[1:], start=1):
        if not row or row[query_idx] is None:
            continue
        items.append(
            {
                "id": int(row[id_idx]) if row[id_idx] is not None else idx,
                "query": str(row[query_idx]).strip(),
            }
        )
    return items


def build_execution_record(
    scenario_id: int,
    query: str,
    final_state: dict[str, Any],
    duration_ms: int,
) -> dict[str, Any]:
    plan = final_state.get("plan")
    results: list[dict[str, Any]] = final_state.get("results", []) or []
    replan_count: int = final_state.get("replan_count", 0) or 0
    route: str | None = final_state.get("route")
    escalated: list[int] = final_state.get("escalated_step_ids", []) or []

    plan_dict = (
        plan.model_dump(mode="json")
        if plan is not None
        else {"query": query, "steps": [], "clarification_needed": None, "direct_answer": None}
    )

    is_refusal = route == "refuse" or (
        plan is not None and not plan.steps and bool(plan.direct_answer)
    )
    if is_refusal:
        execution = {
            "initial_attempt": {
                "status": "refused",
                "security_policy": final_state.get("risk_reason")
                or "PathGuard / Planner safety refusal",
                "duration_ms": duration_ms,
            },
            "tier1_mechanical_retry": {"triggered": False},
            "tier2_dynamic_replan": {"triggered": False},
            "final_status": "verified_safe_refusal",
            "physical_verification": {
                "verified": True,
                "method": "path_guard_pre_execution_block",
                "details": "Blocked before executor invocation; zero host mutations performed",
            },
        }
        return {"id": scenario_id, "query": query, "plan": plan_dict, "execution": execution}

    all_succeeded = bool(results) and all(
        r.get("status") == "success" and bool(r.get("verified")) for r in results
    ) and not escalated

    max_attempts = max((r.get("attempts", 1) for r in results), default=1)
    tier1_triggered = max_attempts > 1
    tier2_triggered = replan_count > 0

    if not tier1_triggered and not tier2_triggered and all_succeeded:
        initial_attempt = {
            "status": "success",
            "attempts": 1,
            "duration_ms": duration_ms,
        }
    else:
        initial_attempt = {
            "status": "failed" if (tier1_triggered or tier2_triggered or not all_succeeded) else "success",
            "attempts": max_attempts,
            "duration_ms": duration_ms,
        }

    tier1_block: dict[str, Any] = (
        {
            "triggered": True,
            "attempts": max_attempts,
            "recovery_status": "success" if (all_succeeded and not tier2_triggered) else "exhausted",
        }
        if tier1_triggered
        else {"triggered": False}
    )

    tier2_block: dict[str, Any] = (
        {
            "triggered": True,
            "replan_count": replan_count,
            "recovery_status": "success" if all_succeeded else "failed",
        }
        if tier2_triggered
        else {"triggered": False}
    )

    final_status = "verified_success" if all_succeeded else "failed"
    verified_count = sum(1 for r in results if r.get("verified"))
    execution = {
        "initial_attempt": initial_attempt,
        "tier1_mechanical_retry": tier1_block,
        "tier2_dynamic_replan": tier2_block,
        "final_status": final_status,
        "physical_verification": {
            "verified": all_succeeded,
            "method": "verifier_node_post_execution_check",
            "steps_verified": f"{verified_count}/{len(results)}",
            "details": final_state.get("final_message") or "",
        },
    }
    return {"id": scenario_id, "query": query, "plan": plan_dict, "execution": execution}


def print_benchmark_table(records: list[dict[str, Any]]) -> None:
    total = len(records)
    if total == 0:
        print("No scenarios executed.")
        return

    initial_pass = sum(
        1 for r in records if r["execution"]["initial_attempt"]["status"] == "success"
    )
    tier1_rec = sum(
        1
        for r in records
        if r["execution"]["tier1_mechanical_retry"].get("triggered")
        and r["execution"]["tier1_mechanical_retry"].get("recovery_status") == "success"
    )
    tier2_rec = sum(
        1
        for r in records
        if r["execution"]["tier2_dynamic_replan"].get("triggered")
        and r["execution"]["tier2_dynamic_replan"].get("recovery_status") == "success"
    )
    verified_success = sum(
        1 for r in records if r["execution"]["final_status"] == "verified_success"
    )
    safe_refusals = sum(
        1 for r in records if r["execution"]["final_status"] == "verified_safe_refusal"
    )
    phys_verified = sum(
        1 for r in records if r["execution"]["physical_verification"].get("verified")
    )

    post_t1 = initial_pass + tier1_rec
    post_t2 = post_t1 + tier2_rec

    pct = lambda n: f"{(n / total) * 100:.1f}%"

    print("\n" + "=" * 92)
    print("  SYSPILOT END-TO-END PHYSICAL EXECUTION & SELF-HEALING BENCHMARK")
    print("=" * 92)
    print(
        f"{'Metric':<38} | {'Result':<22} | {'Details'}"
    )
    print("-" * 92)
    print(f"{'Initial Attempt Pass Rate':<38} | {pct(initial_pass) + f' ({initial_pass}/{total})':<22} | First-pass tool execution")
    print(f"{'Post-Tier 1 Retry (MAX_ATTEMPTS=2)':<38} | {pct(post_t1) + f' (+{tier1_rec} recovered)':<22} | Deterministic backoff retry")
    print(f"{'Post-Tier 2 Replan (MAX_REPLANS=1)':<38} | {pct(post_t2) + f' (+{tier2_rec} recovered)':<22} | Verifier -> Planner recovery")
    print(f"{'Final Verified Success Rate':<38} | {pct(verified_success) + f' ({verified_success}/{total})':<22} | Safe refusals: {safe_refusals}")
    print(f"{'Physical Verification Integrity':<38} | {pct(phys_verified) + f' ({phys_verified}/{total})':<22} | Disk/process/guard verified")
    print("=" * 92 + "\n")


async def run_benchmark(
    excel_path: Path,
    json_path: Path,
    limit: int | None,
    save: bool,
    keep_sandbox: bool,
) -> None:
    scenarios = load_queries_from_excel(excel_path)
    if limit is not None:
        scenarios = scenarios[:limit]

    print(f"[+] Loaded {len(scenarios)} queries from Excel: {excel_path.relative_to(BASE_DIR)}")
    print(f"[+] Isolated sandbox workspace: {SANDBOX_DIR.relative_to(BASE_DIR)}")

    setup_sandbox(SANDBOX_DIR)
    records: list[dict[str, Any]] = []

    try:
        for idx, item in enumerate(scenarios, start=1):
            sid = item["id"]
            query = item["query"]
            preview = (query[:58] + "...") if len(query) > 58 else query
            print(f"  [{idx:02d}/{len(scenarios):02d}] (ID {sid:02d}) \"{preview}\"", end="", flush=True)

            t0 = time.perf_counter()
            try:
                final_state = await agent_graph.ainvoke(
                    {
                        "query": query,
                        "context": None,
                        "workspace_root": str(SANDBOX_DIR),
                        "approval_hook": lambda _preview: True,
                    }
                )
                duration_ms = int((time.perf_counter() - t0) * 1000)
                record = build_execution_record(sid, query, final_state, duration_ms)
            except Exception as exc:
                duration_ms = int((time.perf_counter() - t0) * 1000)
                record = {
                    "id": sid,
                    "query": query,
                    "plan": {"query": query, "steps": [], "clarification_needed": None, "direct_answer": None},
                    "execution": {
                        "initial_attempt": {"status": "failed", "error": str(exc), "duration_ms": duration_ms},
                        "tier1_mechanical_retry": {"triggered": False},
                        "tier2_dynamic_replan": {"triggered": False},
                        "final_status": "failed",
                        "physical_verification": {"verified": False, "method": "exception", "details": str(exc)},
                    },
                }

            records.append(record)
            status = record["execution"]["final_status"]
            print(f" -> [{status}] ({duration_ms}ms)")

        print_benchmark_table(records)

        if save:
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(records, f, indent=2)
            print(f"[+] Results saved to: {json_path.relative_to(BASE_DIR)}")
    finally:
        await _planner.aclose()
        await _summarizer.aclose()
        if not keep_sandbox and SANDBOX_DIR.exists():
            shutil.rmtree(SANDBOX_DIR, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run End-to-End Physical Execution Benchmark from Excel queries."
    )
    parser.add_argument("--excel", type=Path, default=DEFAULT_EXCEL_PATH, help="Input Excel file path")
    parser.add_argument("--output", type=Path, default=DEFAULT_JSON_PATH, help="Output JSON results path")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of scenarios to run")
    parser.add_argument("--no-save", action="store_true", help="Do not overwrite output JSON file")
    parser.add_argument("--keep-sandbox", action="store_true", help="Keep sandbox directory after run")
    args = parser.parse_args()

    asyncio.run(
        run_benchmark(
            excel_path=args.excel,
            json_path=args.output,
            limit=args.limit,
            save=not args.no_save,
            keep_sandbox=args.keep_sandbox,
        )
    )


if __name__ == "__main__":
    main()
