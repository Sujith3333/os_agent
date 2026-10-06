"""
CLI entrypoint for the OS agent.

IMPORTANT: load_dotenv() must run before importing anything from src.graph
or src.executor.tools -- several modules read env vars (CLOUDFLARE_*,
AGENT_WORKSPACE_ROOT) at import time into module-level constants.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import shutil
import subprocess
import sys

from dotenv import load_dotenv

load_dotenv()  # must run before the src.* imports below

# Default workspace, created if missing, before any tool/node touches it.
WORKSPACE_ROOT = os.getenv("AGENT_WORKSPACE_ROOT", os.path.join(os.getcwd(), "workspace"))
Path(WORKSPACE_ROOT).mkdir(parents=True, exist_ok=True)
os.environ["AGENT_WORKSPACE_ROOT"] = WORKSPACE_ROOT  # ensure it's set for tool modules too

from src.graph.graph import build_graph
from src.graph.nodes import _planner, _summarizer
from src.logging import get_logger, setup_logging
from src.utility import LoadingSpinner

setup_logging()
logger = get_logger("main")

ENVIRONMENT = os.getenv("ENVIRONMENT", "production").lower()


def _spawn_development_log_window(log_path: Path) -> subprocess.Popen | None:
    """In development mode, automatically spawns a dedicated terminal window to stream logs live."""
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if not log_path.exists():
            log_path.touch()

        if sys.platform == "win32":
            # Launch separate PowerShell window titled 'OS Agent - Live Diagnostics' streaming only NEW logs
            ps_cmd = (
                f"$host.ui.RawUI.WindowTitle='OS Agent - Live Diagnostics'; "
                f"Write-Host '=== OS Agent Live Diagnostics (Streaming New Logs) ===' -ForegroundColor Cyan; "
                f"Get-Content -Path '{log_path.resolve()}' -Wait -Tail 0"
            )
            return subprocess.Popen(
                ["powershell.exe", "-NoExit", "-Command", ps_cmd],
                creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
        elif sys.platform == "darwin":
            script = f'tell application "Terminal" to do script "tail -n 0 -f \'{log_path.resolve()}\'"'
            return subprocess.Popen(["osascript", "-e", script])
        else:
            for term in ["x-terminal-emulator", "gnome-terminal", "xterm"]:
                if shutil.which(term):
                    return subprocess.Popen([term, "-e", f"tail -n 0 -f '{log_path.resolve()}'"])
            return None
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not spawn live log viewer terminal: %s", exc)
        return None


def cli_approval_hook(preview: str) -> bool:
    """
    Blocking CLI confirmation. Wired into AgentState["approval_hook"] --
    pauses the active spinner so the prompt is not overwritten, prompts the user,
    clears the approval content from the terminal once answered, and resumes the spinner.
    """
    LoadingSpinner.pause_active()
    header = "\n" + "=" * 60 + "\nAPPROVAL REQUIRED\n" + "=" * 60
    footer = "=" * 60
    full_display = f"{header}\n{preview}\n{footer}"

    try:
        print(full_display)
        prompt = "Approve this plan? [y/N]: "
        answer = input(prompt).strip().lower()

        # Erase the entire approval confirmation block and input prompt from the terminal
        cols = shutil.get_terminal_size((80, 20)).columns
        total_lines = 0
        for line in full_display.split("\n"):
            total_lines += max(1, (len(line) + cols - 1) // cols if len(line) > 0 else 1)
        input_len = len(prompt) + len(answer)
        total_lines += max(1, (input_len + cols - 1) // cols if input_len > 0 else 1)

        for _ in range(total_lines):
            sys.stdout.write("\033[F\033[2K")
        sys.stdout.flush()

        return answer in ("y", "yes")
    finally:
        LoadingSpinner.resume_active("Executing...")


def format_session_context(history: list[dict[str, str]], max_turns: int = 4) -> str | None:
    """Formats recent conversation turns into a structured context string for the Planner."""
    if not history:
        return None
    recent = history[-max_turns:]
    lines = []
    for turn in recent:
        lines.append(f"- User asked: {turn['query']}")
        lines.append(f"  Agent response: {turn['response']}")
    return "\n".join(lines)


async def run_query(graph, query: str, context: str | None = None) -> str:
    async with LoadingSpinner():
        result = await graph.ainvoke({
            "query": query,
            "context": context,
            "workspace_root": WORKSPACE_ROOT,
            "approval_hook": cli_approval_hook,
            "results": [],
        })

    msg = result.get("final_message", "No actions were performed.")
    print()
    print(msg)

    # if result.get("escalated_step_ids"):
    #     print(f"(steps needing manual review: {result['escalated_step_ids']})")

    return msg


BANNER = r"""
 -----------------------------------------------------------------
      ____  _____     ___                    __ 
     / __ \/ ___/    /   | ____ ____  ____  / /_
    / / / /\__ \    / /| |/ __ `/ _ \/ __ \/ __/
   / /_/ /___/ /   / ___ / /_/ /  __/ / / / /_  
   \____//____/   /_/  |_\__, /\___/_/ /_/\__/  
                        /____/                  
                    An OS Assistant
 -----------------------------------------------------------------"""


async def main() -> None:
    # In development mode, auto-spawn the second diagnostic terminal window
    if ENVIRONMENT in ("development", "dev"):
        log_dir = os.getenv("LOG_DIR", "logs")
        log_path = Path(log_dir) / "app.log"
        _spawn_development_log_window(log_path)

    print(BANNER)
    print(f" Workspace : {WORKSPACE_ROOT}")
    print(" Commands  : Type a request, or 'exit' to quit.\n")

    # Connect to Cloudflare and pre-warm the connection BEFORE opening input
    async with LoadingSpinner("Establishing connection..."):
        try:
            await _planner.warmup()
            # Ensure few-shot vector store is seeded if empty, reusing the existing instance
            if _planner._prompt_updater:
                vs = _planner._prompt_updater.vector_store
                emb = _planner._prompt_updater.embeddings
                if vs.count() == 0:
                    await vs.seed_if_empty(emb)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Connection warmup issue: %s", exc)

    graph = build_graph()
    session_history: list[dict[str, str]] = []

    try:
        while True:
            try:
                query = (await asyncio.to_thread(input, "> ")).strip()
            except EOFError:
                break

            if not query:
                continue

            cleaned = query.lower().strip().rstrip(".!;")
            if cleaned in {"exit", "quit"}:
                break

            try:
                context = format_session_context(session_history)
                final_msg = await run_query(graph, query, context=context)
                session_history.append({"query": query, "response": final_msg})
            except Exception as exc:  # noqa: BLE001
                logger.error("Request failed: %s", exc, exc_info=True)
                print(f"Something went wrong: {exc}")

            print()
    finally:
        # Clean up the Planner's and Summarizer's pooled HTTP connections on shutdown.
        await _planner.aclose()
        await _summarizer.aclose()
        print("Goodbye.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)