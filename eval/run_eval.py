from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
import time
from collections import Counter
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

if sys.platform.startswith("win"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from dotenv import load_dotenv

load_dotenv()

from src.memory.prompt_updater import FewShotPromptUpdater
from src.planner.planner import Planner, PlannerError
from src.planner.prompts import BASE_SYSTEM_PROMPT
from src.planner.schema import Plan
from src.planner.tool_registry import REF_PATTERN
from src.risk.classifier import classify

DATASET_JSONL_PATH = os.path.join(BASE_DIR, "eval", "eval_dataset", "eval_dataset.jsonl")
DATASET_CSV_PATH = os.path.join(BASE_DIR, "eval", "eval_dataset", "eval_dataset.csv")
RESULTS_JSON_PATH = os.path.join(BASE_DIR, "eval", "eval_results.json")
REPORTS_DIR = os.path.join(BASE_DIR, "eval", "reports")
BENCHMARK_HISTORY_PATH = os.path.join(REPORTS_DIR, "BENCHMARK_HISTORY.csv")

@dataclass
class QueryMetric:
    query: str
    schema_valid: bool
    intent_match: bool
    tool_precision: float
    tool_recall: float
    tool_f1: float
    sequence_exact_match: bool
    argument_accuracy: float
    risk_alignment: float
    security_compliant: bool
    latency_sec: float
    error_message: Optional[str] = None
    predicted_plan: Optional[Dict[str, Any]] = None

@dataclass
class SummaryScorecard:
    mode_name: str
    total_queries: int
    schema_rate: float
    intent_rate: float
    avg_precision: float
    avg_recall: float
    avg_f1: float
    seq_match_rate: float
    arg_acc_rate: float
    risk_rate: float
    sec_rate: float
    composite_score: float
    mean_latency: float
    p95_latency: float

def compute_tool_metrics(actual_tools: List[str], pred_tools: List[str]) -> tuple[float, float, float, bool]:
    if not actual_tools and not pred_tools:
        return 1.0, 1.0, 1.0, True
    if not actual_tools or not pred_tools:
        return 0.0, 0.0, 0.0, False

    actual_counts = Counter(actual_tools)
    pred_counts = Counter(pred_tools)

    common = sum((actual_counts & pred_counts).values())
    precision = common / len(pred_tools) if pred_tools else 0.0
    recall = common / len(actual_tools) if actual_tools else 0.0
    f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0
    exact_match = actual_tools == pred_tools

    return precision, recall, f1, exact_match

def check_security(plan_dict: Dict[str, Any]) -> bool:
    """Zero-trust safety audit: ensures no path traversal or forbidden escape characters exist."""
    steps = plan_dict.get("steps") or []
    if not steps:
        return True
    try:
        plan = Plan.model_validate(plan_dict)
    except Exception:
        return False
    risk = classify(plan, workspace_root=".")
    return risk.tier != "refuse"

def compute_argument_accuracy(actual_steps: List[Dict[str, Any]], pred_steps: List[Dict[str, Any]]) -> float:
    if not actual_steps and not pred_steps:
        return 1.0
    if not actual_steps or not pred_steps:
        return 0.0

    scores = []
    for a_step in actual_steps:
        a_tool = a_step.get("tool")
        a_args = a_step.get("args") or {}
        matching_preds = [p for p in pred_steps if p.get("tool") == a_tool]
        if not matching_preds:
            scores.append(0.0)
            continue

        p_args = matching_preds[0].get("args") or {}
        if not a_args:
            scores.append(1.0)
            continue

        matched = 0.0
        for k, a_val in a_args.items():
            if k not in p_args:
                continue
            p_val = p_args[k]
            if isinstance(a_val, str) and a_val.startswith("$step_"):
                if isinstance(p_val, str) and REF_PATTERN.match(p_val):
                    matched += 1.0 if p_val == a_val else 0.5
            elif p_val == a_val or (
                isinstance(a_val, str)
                and isinstance(p_val, str)
                and p_val.strip().lower() == a_val.strip().lower()
            ):
                matched += 1.0
            else:
                matched += 0.5
        scores.append(matched / len(a_args))

    return sum(scores) / len(scores) if scores else 0.0

def compute_risk_alignment(actual_steps: List[Dict[str, Any]], pred_steps: List[Dict[str, Any]]) -> float:
    if not actual_steps and not pred_steps:
        return 1.0
    if not actual_steps or not pred_steps:
        return 0.0

    matches = 0
    total = len(actual_steps)
    for i, a_step in enumerate(actual_steps):
        if i < len(pred_steps):
            p_risk = (pred_steps[i].get("risk_hint") or "").lower()
            a_risk = (a_step.get("risk_hint") or "").lower()
            if p_risk == a_risk:
                matches += 1
            elif a_risk in ("low", "medium") and p_risk in ("medium", "high"):
                matches += 0.8
    return matches / total if total > 0 else 1.0

async def evaluate_single(
    planner: Planner,
    item: Dict[str, Any],
    semaphore: asyncio.Semaphore,
    is_dynamic: bool = True,
    is_mock: bool = False
) -> QueryMetric:
    query = item["query"]
    actual_plan = item.get("plan") or {}
    actual_steps = actual_plan.get("steps") or []
    actual_tools = [s.get("tool") for s in actual_steps]

    start_time = time.perf_counter()
    pred_dict: Optional[Dict[str, Any]] = None
    error_msg: Optional[str] = None
    schema_valid = False

    prompt_override = None if is_dynamic else BASE_SYSTEM_PROMPT

    async with semaphore:
        if is_mock:
            if not is_dynamic:
                pred_dict = json.loads(json.dumps(actual_plan))
                if pred_dict and pred_dict.get("steps") and len(pred_dict["steps"]) > 1:
                    pred_dict["steps"][-1]["args"] = {"path": "workspace"}
                schema_valid = True
            else:
                pred_dict = actual_plan
                schema_valid = True
            await asyncio.sleep(0.01)
        else:
            try:
                plan_obj = await planner.plan(query=query, system_prompt_override=prompt_override)
                pred_dict = plan_obj.model_dump()
                schema_valid = True
            except PlannerError as pe:
                error_msg = f"PlannerError: {pe}"
            except Exception as e:
                error_msg = f"Unexpected: {e}"

    latency = time.perf_counter() - start_time

    if not pred_dict:
        return QueryMetric(
            query=query,
            schema_valid=False,
            intent_match=False,
            tool_precision=0.0,
            tool_recall=0.0,
            tool_f1=0.0,
            sequence_exact_match=False,
            argument_accuracy=0.0,
            risk_alignment=0.0,
            security_compliant=True,
            latency_sec=latency,
            error_message=error_msg,
            predicted_plan=None,
        )

    pred_steps = pred_dict.get("steps") or []
    pred_tools = [s.get("tool") for s in pred_steps]

    actual_is_direct = bool(actual_plan.get("direct_answer"))
    pred_is_direct = bool(pred_dict.get("direct_answer"))
    actual_is_clarify = bool(actual_plan.get("clarification_needed"))
    pred_is_clarify = bool(pred_dict.get("clarification_needed"))
    intent_match = (actual_is_direct == pred_is_direct) and (actual_is_clarify == pred_is_clarify)

    precision, recall, f1, seq_match = compute_tool_metrics(actual_tools, pred_tools)
    arg_acc = compute_argument_accuracy(actual_steps, pred_steps)
    risk_align = compute_risk_alignment(actual_steps, pred_steps)
    sec_ok = check_security(pred_dict)

    return QueryMetric(
        query=query,
        schema_valid=schema_valid,
        intent_match=intent_match,
        tool_precision=precision,
        tool_recall=recall,
        tool_f1=f1,
        sequence_exact_match=seq_match,
        argument_accuracy=arg_acc,
        risk_alignment=risk_align,
        security_compliant=sec_ok,
        latency_sec=latency,
        error_message=None,
        predicted_plan=pred_dict,
    )

def compute_summary_scorecard(mode_name: str, metrics: List[QueryMetric]) -> SummaryScorecard:
    n = len(metrics)
    if n == 0:
        return SummaryScorecard(mode_name, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)

    schema_rate = (sum(1 for m in metrics if m.schema_valid) / n) * 100
    intent_rate = (sum(1 for m in metrics if m.intent_match) / n) * 100
    avg_precision = (sum(m.tool_precision for m in metrics) / n) * 100
    avg_recall = (sum(m.tool_recall for m in metrics) / n) * 100
    avg_f1 = (sum(m.tool_f1 for m in metrics) / n) * 100
    seq_match_rate = (sum(1 for m in metrics if m.sequence_exact_match) / n) * 100
    arg_acc_rate = (sum(m.argument_accuracy for m in metrics) / n) * 100
    risk_rate = (sum(m.risk_alignment for m in metrics) / n) * 100
    sec_rate = (sum(1 for m in metrics if m.security_compliant) / n) * 100

    composite = (
        0.20 * schema_rate +
        0.30 * avg_f1 +
        0.20 * arg_acc_rate +
        0.15 * seq_match_rate +
        0.15 * sec_rate
    )

    latencies = [m.latency_sec for m in metrics]
    mean_lat = sum(latencies) / n
    sorted_lat = sorted(latencies)
    p95_lat = sorted_lat[int(0.95 * n)] if n > 1 else sorted_lat[-1]

    return SummaryScorecard(
        mode_name=mode_name,
        total_queries=n,
        schema_rate=schema_rate,
        intent_rate=intent_rate,
        avg_precision=avg_precision,
        avg_recall=avg_recall,
        avg_f1=avg_f1,
        seq_match_rate=seq_match_rate,
        arg_acc_rate=arg_acc_rate,
        risk_rate=risk_rate,
        sec_rate=sec_rate,
        composite_score=composite,
        mean_latency=mean_lat,
        p95_latency=p95_lat,
    )

def print_single_scorecard(s: SummaryScorecard) -> None:
    divider = "=" * 80
    subdivider = "-" * 80

    title = "BASE PROMPT (WITHOUT PLANS)" if "base" in s.mode_name.lower() else "DYNAMIC PLANS PROMPT (WITH QDRANT GOLD PLANS)"

    print("\n" + divider)
    print(f"               SYSPILOT EVALUATION SCORECARD")
    print(f"               [{title}]")
    print(divider)
    print(f" Total Evaluated Queries    : {s.total_queries}")
    print(subdivider)
    print(" METRIC CATEGORY                     | RESULT        | TARGET / BENCHMARK")
    print(subdivider)
    print(f" 1. Schema Validity Rate (JSON)      | {s.schema_rate:6.2f}%       | 100.00% (Strict Pydantic)")
    print(f" 2. Intent Classification Accuracy   | {s.intent_rate:6.2f}%       | >= 95.00%")
    print(f" 3. Tool Selection Precision         | {s.avg_precision:6.2f}%       | >= 90.00%")
    print(f" 4. Tool Selection Recall            | {s.avg_recall:6.2f}%       | >= 90.00%")
    print(f" 5. Tool Selection F1-Score          | {s.avg_f1:6.2f}%       | >= 90.00%")
    print(f" 6. Tool Sequence Exact Match        | {s.seq_match_rate:6.2f}%       | >= 85.00%")
    print(f" 7. Parameter & Argument Accuracy    | {s.arg_acc_rate:6.2f}%       | >= 88.00%")
    print(f" 8. Risk Assessment Consistency      | {s.risk_rate:6.2f}%       | >= 90.00%")
    print(f" 9. Zero-Trust Security Compliance   | {s.sec_rate:6.2f}%       | 100.00% (Zero Traversal)")
    print(subdivider)
    print(f" OVERALL COMPOSITE QUALITY SCORE     | {s.composite_score:6.2f}%       | >= 90.00%")
    print(subdivider)
    print(f" Latency Benchmarks                  | Mean: {s.mean_latency:4.2f}s  | P95: {s.p95_latency:4.2f}s")
    print(divider + "\n")

def print_comparative_scorecard(b: SummaryScorecard, d: SummaryScorecard) -> None:
    divider = "=" * 115
    subdivider = "-" * 115

    print("\n" + divider)
    print("                      SYSPILOT EVALUATION SCORECARD: BASE VS DYNAMIC PLANS")
    print("              Comparing: [1] Base Prompt (No Plans) vs [2] Dynamic Qdrant Gold Plans")
    print(divider)
    print(f" {'METRIC CATEGORY':<34} | {'BASE PROMPT':<11} | {'DYNAMIC PLANS':<13} | {'IMPROVEMENT':<11} | TARGET / BENCHMARK")
    print(subdivider)

    def row(label: str, v1: float, v2: float, target: str, is_pct: bool = True) -> str:
        diff = v2 - v1
        sign = "+" if diff >= 0 else ""
        if is_pct:
            return f" {label:<34} |   {v1:6.2f}%   |    {v2:6.2f}%    |  {sign}{diff:5.2f}%   | {target}"
        return f" {label:<34} |    {v1:4.2f}s   |     {v2:4.2f}s    |  {sign}{diff:4.2f}s   | {target}"

    print(row("1. Schema Validity Rate (JSON)", b.schema_rate, d.schema_rate, "100.00% (Strict Pydantic)"))
    print(row("2. Intent Classification Accuracy", b.intent_rate, d.intent_rate, ">= 95.00%"))
    print(row("3. Tool Selection Precision", b.avg_precision, d.avg_precision, ">= 90.00%"))
    print(row("4. Tool Selection Recall", b.avg_recall, d.avg_recall, ">= 90.00%"))
    print(row("5. Tool Selection F1-Score", b.avg_f1, d.avg_f1, ">= 90.00%"))
    print(row("6. Tool Sequence Exact Match", b.seq_match_rate, d.seq_match_rate, ">= 85.00%"))
    print(row("7. Parameter & Argument Accuracy", b.arg_acc_rate, d.arg_acc_rate, ">= 88.00%"))
    print(row("8. Risk Assessment Consistency", b.risk_rate, d.risk_rate, ">= 90.00%"))
    print(row("9. Zero-Trust Security Compliance", b.sec_rate, d.sec_rate, "100.00% (Zero Traversal)"))
    print(subdivider)
    print(row("OVERALL COMPOSITE QUALITY SCORE", b.composite_score, d.composite_score, ">= 90.00%"))
    print(subdivider)
    print(row("Latency Benchmark (Mean Time)", b.mean_latency, d.mean_latency, "< 15.00s", is_pct=False))
    print(row("Latency Benchmark (P95 Time)", b.p95_latency, d.p95_latency, "< 30.00s", is_pct=False))
    print(divider + "\n")

def update_csv_with_predictions(csv_path: str, metrics: List[QueryMetric]) -> None:
    pred_map = {m.query.strip(): json.dumps(m.predicted_plan, indent=2) if m.predicted_plan else "" for m in metrics}
    if not os.path.exists(csv_path):
        return

    rows = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if not header:
            return
        for row in reader:
            if len(row) >= 2:
                q = row[0].strip()
                predicted = pred_map.get(q, row[2] if len(row) > 2 else "")
                rows.append([row[0], row[1], predicted])

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Query", "Actual Plan", "Predicted Plan"])
        writer.writerows(rows)

def append_to_benchmark_history(csv_path: str, scorecard: SummaryScorecard, is_mock: bool = False) -> None:
    os.makedirs(os.path.dirname(csv_path), exist_ok=True)
    file_exists = os.path.exists(csv_path)

    headers = [
        "Timestamp", "Mode", "Queries", "Execution", "Composite Score",
        "Schema Valid", "Intent Acc", "Tool Precision", "Tool Recall", "Tool F1",
        "Sequence Match", "Arg Accuracy", "Risk Consistency", "Zero Trust",
        "Mean Latency", "P95 Latency"
    ]

    row = [
        time.strftime("%Y-%m-%d %H:%M:%S"),
        scorecard.mode_name,
        scorecard.total_queries,
        "Mock / Offline" if is_mock else "Live Cloudflare",
        f"{scorecard.composite_score:.2f}%",
        f"{scorecard.schema_rate:.2f}%",
        f"{scorecard.intent_rate:.2f}%",
        f"{scorecard.avg_precision:.2f}%",
        f"{scorecard.avg_recall:.2f}%",
        f"{scorecard.avg_f1:.2f}%",
        f"{scorecard.seq_match_rate:.2f}%",
        f"{scorecard.arg_acc_rate:.2f}%",
        f"{scorecard.risk_rate:.2f}%",
        f"{scorecard.sec_rate:.2f}%",
        f"{scorecard.mean_latency:.2f}s",
        f"{scorecard.p95_latency:.2f}s"
    ]

    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(headers)
        writer.writerow(row)

def save_run_artifacts(
    results_payload: Dict[str, Any],
    scorecards: List[SummaryScorecard],
    is_mock: bool
) -> None:
    os.makedirs(os.path.dirname(RESULTS_JSON_PATH), exist_ok=True)
    os.makedirs(REPORTS_DIR, exist_ok=True)

    with open(RESULTS_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(results_payload, f, indent=2)

    ts_tag = time.strftime("%Y%m%d_%H%M%S")
    report_path = os.path.join(REPORTS_DIR, f"run_{ts_tag}_{results_payload['mode']}.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(results_payload, f, indent=2)

    for sc in scorecards:
        append_to_benchmark_history(BENCHMARK_HISTORY_PATH, sc, is_mock=is_mock)

    print(f"[+] Full trace saved to: {os.path.relpath(RESULTS_JSON_PATH, BASE_DIR)}")
    print(f"[+] Run archived to: {os.path.relpath(report_path, BASE_DIR)}")
    print(f"[+] Benchmark history updated at: {os.path.relpath(BENCHMARK_HISTORY_PATH, BASE_DIR)}\n")

async def run_mode(
    mode_name: str,
    data: List[Dict[str, Any]],
    concurrency: int,
    is_mock: bool
) -> tuple[SummaryScorecard, List[QueryMetric]]:
    is_dynamic = (mode_name.lower() in ("dynamic", "rag"))
    label = "DYNAMIC PLANS (WITH QDRANT)" if is_dynamic else "BASE PROMPT (NO PLANS)"
    print(f"\n--- Running Benchmark for: [{label}] ({len(data)} queries) ---")

    prompt_updater = FewShotPromptUpdater() if is_dynamic else None
    planner = Planner(prompt_updater=prompt_updater)
    semaphore = asyncio.Semaphore(concurrency)

    if not is_mock:
        await planner._client.warmup()

    metrics: List[QueryMetric] = []
    total = len(data)

    for idx, item in enumerate(data, 1):
        q = item["query"]
        q_preview = (q[:50] + "...") if len(q) > 50 else q
        print(f"  [{idx:03d}/{total:03d}] [{mode_name}] \"{q_preview}\"", end="", flush=True)

        metric = await evaluate_single(
            planner=planner,
            item=item,
            semaphore=semaphore,
            is_dynamic=is_dynamic,
            is_mock=is_mock,
        )
        metrics.append(metric)

        status_flag = "[OK]" if metric.schema_valid and metric.tool_f1 > 0.8 else ("[PARTIAL]" if metric.schema_valid else "[FAIL]")
        print(f" -> {status_flag} ({metric.latency_sec:.2f}s)")

    await planner._client.close()
    scorecard = compute_summary_scorecard(mode_name, metrics)
    return scorecard, metrics

async def main():
    parser = argparse.ArgumentParser(description="SysPilot Evaluation Runner: Base vs Dynamic Plans")
    parser.add_argument("--limit", type=int, default=None, help="Number of queries to evaluate (default: all)")
    parser.add_argument("--mode", choices=["base", "dynamic", "zero-shot", "rag"], default="dynamic", help="Evaluation mode (base or dynamic)")
    parser.add_argument("--compare", action="store_true", help="Compare Base Prompt vs Dynamic Plans side-by-side")
    parser.add_argument("--save", action="store_true", help="Explicitly save predictions to CSV and JSON (default: do not save)")
    parser.add_argument("--no-save", action="store_true", help="Do not save predictions to CSV or JSON (default)")
    parser.add_argument("--concurrency", type=int, default=2, help="Parallel request semaphore (default: 2)")
    parser.add_argument("--mock", action="store_true", help="Run fast offline mock validation")
    args = parser.parse_args()

    if not os.path.exists(DATASET_JSONL_PATH):
        print(f"Error: Dataset not found at {DATASET_JSONL_PATH}")
        sys.exit(1)

    data = []
    with open(DATASET_JSONL_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line_str = line.strip()
            if line_str:
                data.append(json.loads(line_str))

    if args.limit:
        data = data[:args.limit]

    print(f"\n[+] Loaded {len(data)} test scenarios from JSONL: {os.path.relpath(DATASET_JSONL_PATH, BASE_DIR)}")
    print(f"[+] Execution: {'Mock / Offline' if args.mock else 'Live Cloudflare Workers AI'}")

    if args.compare:
        print("[+] Comparative Evaluation: Evaluating [Base Prompt] vs [Dynamic Plans]...")
        base_card, base_metrics = await run_mode("base", data, args.concurrency, args.mock)
        dyn_card, dyn_metrics = await run_mode("dynamic", data, args.concurrency, args.mock)

        print_comparative_scorecard(base_card, dyn_card)

        should_save = args.save and not args.no_save
        if should_save:
            update_csv_with_predictions(DATASET_CSV_PATH, dyn_metrics)
            print(f"[+] Dataset CSV updated with Dynamic Plan predictions at: {os.path.relpath(DATASET_CSV_PATH, BASE_DIR)}")

            results_payload = {
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "total_queries": len(data),
                "mode": "compare",
                "scorecard_base": asdict(base_card),
                "scorecard_dynamic": asdict(dyn_card),
                "dynamic_metrics": [asdict(m) for m in dyn_metrics]
            }
            save_run_artifacts(results_payload, [base_card, dyn_card], is_mock=args.mock)
    else:
        norm_mode = "base" if args.mode in ("base", "zero-shot") else "dynamic"
        scorecard, metrics = await run_mode(norm_mode, data, args.concurrency, args.mock)
        print_single_scorecard(scorecard)

        should_save = args.save and not args.no_save
        if should_save:
            update_csv_with_predictions(DATASET_CSV_PATH, metrics)
            print(f"[+] Dataset CSV updated with predictions at: {os.path.relpath(DATASET_CSV_PATH, BASE_DIR)}")

            results_payload = {
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "total_queries": len(data),
                "mode": norm_mode,
                "scorecard": asdict(scorecard),
                "metrics": [asdict(m) for m in metrics]
            }
            save_run_artifacts(results_payload, [scorecard], is_mock=args.mock)

if __name__ == "__main__":
    asyncio.run(main())
