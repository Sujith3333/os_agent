"""
Human Confirm -- blocks on explicit human approval.

Order of operations here matters (this is the answer to Situation 2):
  1. Ground every reference against REAL, current system state
     (resolvers.ground_plan) -- this actually calls find_processes_by_name
     etc. live, read-only.
  2. If grounding failed (no match) or was ambiguous (multiple matches),
     refuse BEFORE ever asking the human -- there's nothing meaningful to
     approve yet.
  3. Only if grounding is clean, render a preview with REAL resolved values
     (never a raw PID/placeholder) and wait for approval.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Callable

from src.planner.schema import Plan

from .diff_preview import has_blocking_grounding_issue, render_preview
from .resolvers import ground_plan

logger = logging.getLogger("confirm")


@dataclass
class ConfirmOutcome:
    approved: bool
    reason: str
    preview: str


# Injected by the caller (CLI prompt, web UI callback, etc). Defaults to
# always-decline so the system fails closed if nobody wires a real UI.
ApprovalHook = Callable[[str], bool]


def _default_approval_hook(preview: str) -> bool:
    return False


def confirm_plan(
    plan: Plan,
    workspace_root: str,
    approval_hook: ApprovalHook = _default_approval_hook,
) -> ConfirmOutcome:
    groundings = ground_plan(plan, workspace_root)

    blocking_reason = has_blocking_grounding_issue(groundings)
    preview = render_preview(plan, groundings)

    if blocking_reason:
        # Refuse BEFORE the human ever sees an approve/decline prompt --
        # there's nothing real to approve.
        logger.warning("Human confirmation blocked by grounding issue: %s", blocking_reason)
        return ConfirmOutcome(approved=False, reason=blocking_reason, preview=preview)

    approved = approval_hook(preview)
    reason = "approved by human" if approved else "declined by human"
    logger.info("Human confirmation result: %s (%s)", "approved" if approved else "declined", reason)
    return ConfirmOutcome(approved=approved, reason=reason, preview=preview)
