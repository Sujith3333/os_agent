"""
Node functions for the OS agent graph.

Only `planner_node` is fully implemented here (per your request). The rest
are stubbed with the correct signatures + TODOs so the graph wiring in
graph.py is complete and runnable end-to-end once you fill them in --
each stub matches the responsibilities from the architecture diagram.
"""

from __future__ import annotations

import logging

from src.planner import Planner, PlannerError

from .state import AgentState, StepResult

logger = logging.getLogger("graph.nodes")

# Single shared Planner instance (holds the OpenAI-compatible client).
_planner = Planner()


async def planner_node(state: AgentState) -> dict:
    """Planner (LLM): understand intent, draft a Plan."""
    try:
        plan = await _planner.plan(query=state["query"], context=state.get("context"))
    except PlannerError as exc:
        logger.error("Planner failed: %s", exc)
        return {
            "plan": None,
            "clarification_needed": None,
            "final_message": f"I couldn't build a safe plan for that request: {exc}",
        }

    if plan.clarification_needed:
        return {
            "plan": plan,
            "clarification_needed": plan.clarification_needed,
            "final_message": plan.clarification_needed,
        }

    return {"plan": plan, "clarification_needed": None}


def risk_classifier_node(state: AgentState) -> dict:
    """
    Risk Classifier (deterministic, code-level). NOT an LLM.
    TODO: implement in src/risk/classifier.py and call it here.
    - check each step's tool + args against denylist
    - resolve paths, block traversal/symlink tricks
    - classify overall risk tier: low / medium / high / refuse
    """
    plan = state.get("plan")
    if plan is None or not plan.steps:
        return {"risk_tier": "refuse", "risk_reason": "no plan to classify"}

    # Placeholder logic -- replace with src.risk.classifier.classify(plan)
    risk_tier = "medium"
    risk_reason = "TODO: real risk classification not yet wired in"
    return {"risk_tier": risk_tier, "risk_reason": risk_reason}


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
    return {"route": route}


def human_confirm_node(state: AgentState) -> dict:
    """
    Human Confirm: render a diff/preview and block on explicit approval.
    TODO: implement in src/confirm/confirm.py -- wire to your UI/CLI prompt.
    Must default to human_approved = False on timeout/no response
    (fail-closed, never auto-approve).
    """
    logger.info("Awaiting human confirmation for plan: %s", state.get("plan"))
    # Placeholder -- replace with real blocking UI/CLI confirmation call.
    human_approved = False
    return {"human_approved": human_approved}


def refuse_node(state: AgentState) -> dict:
    """Refuse: fail-closed, never touches the executor."""
    reason = state.get("risk_reason", "request blocked by policy")
    return {
        "final_message": f"I can't perform that action: {reason}",
        "results": [],
    }


def executor_node(state: AgentState) -> dict:
    """
    Tool Executor (plain Python, local tools only).
    Dispatch each PlanStep to its named tool function in src/executor/executor.py.
    """
    from src.executor import execute_step

    plan = state.get("plan")
    results: list[StepResult] = []
    if not plan or not plan.steps:
        return {"results": results}

    for step in plan.steps:
        try:
            output = execute_step(step.tool.value, step.args)
            if isinstance(output, str) and (output.startswith("Error") or output.startswith("Execution error:")):
                results.append(
                    StepResult(
                        step_id=step.step_id,
                        tool=step.tool.value,
                        args=step.args,
                        status="failed",
                        verified=False,
                        attempts=1,
                        error=output,
                    )
                )
                break
            else:
                results.append(
                    StepResult(
                        step_id=step.step_id,
                        tool=step.tool.value,
                        args=step.args,
                        status="success",
                        verified=False,
                        attempts=1,
                        error=None,
                    )
                )
        except Exception as exc:
            results.append(
                StepResult(
                    step_id=step.step_id,
                    tool=step.tool.value,
                    args=step.args,
                    status="failed",
                    verified=False,
                    attempts=1,
                    error=str(exc),
                )
            )
            break

    return {"results": results}


def verifier_node(state: AgentState) -> dict:
    """
    Verifier (deterministic, code-level). NOT an LLM.
    TODO: implement in src/verifier/verifier.py
    - confirm real outcome occurred (e.g. os.path.exists, psutil.pid_exists)
    - retry failed/partial actions <= 2 times
    - escalate to human on repeated failure
    """
    results = state.get("results", [])
    # Placeholder pass-through -- replace with real state checks per tool.
    return {"results": results}


def audit_node(state: AgentState) -> dict:
    """
    Audit Log & Response.
    TODO: implement in src/audit/logger.py -- append-only JSONL write of
    plan, risk decision, route, results, timestamps.
    """
    entry = {
        "query": state.get("query"),
        "route": state.get("route"),
        "risk_tier": state.get("risk_tier"),
        "results": state.get("results", []),
    }
    entries = state.get("audit_entries", [])
    entries.append(entry)

    final_message = state.get("final_message") or "Done."
    return {"audit_entries": entries, "final_message": final_message}
