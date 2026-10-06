"""
Node functions for the OS agent graph.

All eight nodes are fully implemented and wired to the real deterministic
logic in src/risk, src/confirm, src/executor, src/verifier, and src/audit.
"""

from __future__ import annotations

import logging
import os
from dotenv import load_dotenv

# Load environment variables from .env
load_dotenv()

from src.audit import AuditEntry, append_entry
from src.confirm import confirm_plan
from src.executor import run_plan
from src.executor.executor import _invoke_tool
from src.memory import FewShotPromptUpdater
from src.planner import Planner, PlannerError, Summarizer
from src.risk import classify
from src.verifier import steps_needing_escalation, steps_needing_retry, verify_results

from .state import AgentState

logger = logging.getLogger("graph.nodes")

# Single shared FewShotPromptUpdater, Planner, and Summarizer instances (holding pooled clients).
_prompt_updater = FewShotPromptUpdater()
_planner = Planner(prompt_updater=_prompt_updater)
_summarizer = Summarizer()

# Root directory the agent is allowed to touch. All Planner-emitted paths
# are workspace-relative and get resolved against this before any risk
# check or execution -- see risk/path_guard.py.
WORKSPACE_ROOT = os.getenv("AGENT_WORKSPACE_ROOT", os.path.join(os.getcwd(), "workspace"))


async def planner_node(state: AgentState) -> dict:
    """
    Planner (LLM). Three possible outcomes on the returned Plan, enforced
    mutually exclusive by Plan's model_validator:
      - direct_answer: no tools needed -> final_message set directly here.
      - clarification_needed: ambiguous tool request -> same, final_message set.
      - steps: real plan -> final_message left unset, continues into the
        safety pipeline; audit_node will call the Summarizer once results exist.
    """
    try:
        plan = await _planner.plan(query=state["query"], context=state.get("context"))
    except PlannerError as exc:
        logger.error("Planner failed: %s", exc)
        return {
            "plan": None,
            "clarification_needed": None,
            "final_message": f"I couldn't build a safe plan for that request: {exc}",
        }

    if plan.direct_answer:
        return {"plan": plan, "final_message": plan.direct_answer}
    if plan.clarification_needed:
        return {
            "plan": plan,
            "clarification_needed": plan.clarification_needed,
            "final_message": plan.clarification_needed,
        }

    return {"plan": plan, "clarification_needed": None}

#   If the user asks: "List files in my Downloads folder"

#     {
#       "query": "List files in my Downloads folder",
#       "steps": [
#         {
#           "step_id": 1,
#           "tool": "list_files",
#           "args": {
#             "folder": "Downloads"
#           },
#           "reason": "Read the contents of the user's Downloads directory.",
#           "risk_hint": "low"
#         }
#       ],
#       "clarification_needed": null
#     }

#   #### Example B (Clarification Needed):

#   If the user's request is ambiguous: "Clean up my files"

#     {
#       "query": "Clean up my files",
#       "steps": [],
#       "clarification_needed": "Which directory would you like me to organize, and what criteria (e.g. file extensions) should I use to organize them?"
#     }


def risk_classifier_node(state: AgentState) -> dict:
    """
    Risk Classifier (deterministic, code-level). NOT an LLM.

    Runs src.risk.classify(), which:
      1. Validates structural dependencies (Situation 1) -- e.g. rejects a
         plan where kill_process_by_pid uses a literal/invented PID instead
         of a $step_N reference to a prior lookup step.
      2. Resolves literal path args and rejects traversal / denylisted paths.
      3. Classifies the overall risk tier as the max severity across steps.
    """
    plan = state.get("plan")
    if plan is None or not plan.steps:
        return {"risk_tier": "refuse", "risk_reason": "no plan to classify"}

    result = classify(plan, workspace_root=WORKSPACE_ROOT)
    return {"risk_tier": result.tier, "risk_reason": "; ".join(result.reasons)}


def router_node(state: AgentState) -> dict:
    """
    Router (routing only, no reasoning). Maps risk_tier -> route.
    The actual branching happens via the conditional edge in graph.py;
    this node just records the decision for the audit trail.
    """
    risk_tier = state.get("risk_tier")
    mapping = {
        "low": "auto_execute",
        "medium": "human_confirm",
        "high": "human_confirm",
        "refuse": "refuse",
    }
    route = mapping.get(risk_tier, "refuse")
    logger.info("Routing decision: risk_tier='%s' -> route='%s'", risk_tier, route)
    return {"route": route}


def auto_execute_node(state: AgentState) -> dict:
    """
    Auto-Execute: low-risk, reversible, read-only-ish steps skip human
    confirmation entirely. No reasoning here -- risk_classifier_node
    already decided this plan qualifies. This node exists (rather than
    routing straight to executor) so it shows up distinctly in the audit
    trail and mirrors the architecture diagram exactly.
    """
    logger.info("Auto-executing low-risk plan: %s", state.get("query"))
    return {}


def human_confirm_node(state: AgentState) -> dict:
    """
    Human Confirm: grounds every referenced arg against REAL, current
    system state (Situation 2), refuses outright if grounding is
    unresolved/ambiguous, and only then renders a preview and blocks on
    explicit human approval. Fails closed (declined) if no UI hook is wired.
    """
    plan = state.get("plan")
    if plan is None:
        return {"human_approved": False}

    # TODO: replace with a real UI/CLI callback, e.g. passed in via config
    # or dependency-injected into build_graph(). Defaults to fail-closed.
    approval_hook = state.get("approval_hook") or (lambda preview: False)

    outcome = confirm_plan(plan, workspace_root=WORKSPACE_ROOT, approval_hook=approval_hook)
    logger.info("Human confirm outcome: %s | %s", outcome.approved, outcome.reason)

    return {
        "human_approved": outcome.approved,
        "risk_reason": outcome.reason if not outcome.approved else state.get("risk_reason"),
        "final_message": outcome.preview if not outcome.approved else None,
    }


def refuse_node(state: AgentState) -> dict:
    """Refuse: fail-closed, never touches the executor."""
    reason = state.get("risk_reason", "request blocked by policy")
    logger.warning("Request refused: %s", reason)
    return {
        "results": [],
    }


def executor_node(state: AgentState) -> dict:
    """
    Tool Executor (plain Python, local tools only). Dispatches each
    PlanStep to its real implementation via src.executor.run_plan.

    Handles two entry conditions:
      - First pass: state["results"] is empty -> run the whole plan fresh.
      - Retry pass (looped back from verifier_node): only steps flagged by
        steps_needing_retry are re-executed, using their SAME resolved args
        from the prior attempt (not re-derived) -- see graph.py's retry
        edge. Already-successful steps are left untouched.
    """
    plan = state.get("plan")
    if plan is None:
        return {"results": []}

    workspace_root = state.get("workspace_root") or WORKSPACE_ROOT
    existing_results = state.get("results", [])

    if not existing_results:
        results = run_plan(plan, workspace_root)
        return {"results": results}

    # Retry pass: only re-run steps the verifier flagged, in place.
    results_by_id = {r["step_id"]: r for r in existing_results}
    retry_ids = {
        r["step_id"] for r in existing_results
        if r["status"] != "success" or not r["verified"]
    }

    for step in plan.steps:
        if step.step_id not in retry_ids:
            continue
        prior = results_by_id[step.step_id]
        attempts = prior["attempts"] + 1
        try:
            content, artifact = _invoke_tool(step.tool.value, prior["resolved_args"], step.step_id)
            results_by_id[step.step_id] = {
                **prior, "status": "success", "output": artifact, "message": content,
                "attempts": attempts, "error": None,
            }
        except Exception as exc:  # noqa: BLE001
            results_by_id[step.step_id] = {
                **prior, "status": "failed", "attempts": attempts,
                "error": f"{type(exc).__name__}: {exc}",
            }
        logger.info("Retried step %d, attempt %d", step.step_id, attempts)

    ordered = [results_by_id[s.step_id] for s in plan.steps]
    return {"results": ordered}


def verifier_node(state: AgentState) -> dict:
    """
    Verifier (deterministic, code-level). NOT an LLM. Re-checks real
    system state after execution, then decides retry vs escalate.
    Escalated step IDs are recorded for the audit log; the actual retry
    loop is a graph-level conditional edge (see graph.py:route_after_verifier).
    """
    workspace_root = state.get("workspace_root") or WORKSPACE_ROOT
    results = verify_results(state.get("results", []), workspace_root)

    escalated = steps_needing_escalation(results)
    if escalated:
        logger.warning("Steps escalated after exhausting retries: %s", escalated)

    return {"results": results, "escalated_step_ids": escalated}


async def audit_node(state: AgentState) -> dict:
    """
    Audit Log & Response. ALL paths converge here now (direct_answer,
    clarification_needed, refuse, and executed-steps).

    The Summarizer is only invoked when there's something to summarize:
    real `results` from tool execution. For direct_answer/clarification/
    refuse, final_message is already set and results is empty -- calling
    the Summarizer there would just be a wasted API call producing a worse
    version of a message that's already correct.
    """
    results = state.get("results", [])
    escalated = state.get("escalated_step_ids", [])
    plan = state.get("plan")

    entry = AuditEntry(
        query=state.get("query", ""),
        plan_steps=[s.model_dump() for s in plan.steps] if plan else [],
        risk_tier=state.get("risk_tier"),
        risk_reason=state.get("risk_reason"),
        route=state.get("route"),
        human_approved=state.get("human_approved"),
        results=[dict(r) for r in results],
        escalated_step_ids=escalated,
        final_message=state.get("final_message"),
    )
    append_entry(entry)

    if state.get("route") == "refuse":
        # Pass refusal reason to summarizer to produce a friendly user-facing explanation
        final_message = await _summarizer.summarize_refusal(
            state.get("query", ""), state.get("risk_reason", "request blocked by policy")
        )
    elif state.get("final_message") and not results:
        # direct_answer / clarification_needed -- already final.
        final_message = state["final_message"]
    elif not results:
        final_message = "No actions were performed."
    else:
        final_message = await _summarizer.summarize(state.get("query", ""), results, escalated)

    logger.info("Audit entry appended for query: '%s' (final message: %s)", entry.query, final_message)
    return {"final_message": final_message}
