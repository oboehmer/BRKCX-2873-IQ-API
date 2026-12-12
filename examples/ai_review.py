"""BRKCX-2873: Cisco IQ AI API with an approval gate.

The agent may only *propose* a change. With approvalMode INTERACTIVE the run pauses with an
approvalBlock; this script shows the proposal and sends APPROVE or DENY with the resume call.

  uv run python examples/ai_review.py importance            # Example A: review device importance
  uv run python examples/ai_review.py resourcegroup         # Example B: propose a resource group
  uv run python examples/ai_review.py importance --propose-only   # default approval mode (FAIL_CLOSED):
                                                         # the agent answers with the call it would make

Decisions: --decision ask (default, prompts you) | approve | deny
Notes: the demo key needs a role that may change data for an APPROVE to take effect. Stateful runs
(state.mode RUN) returned HTTP 500 on the demo account on 2026-12-12: re-test before the session.
"""

import argparse
import json
from collections.abc import Callable
from typing import Any

from iq_api import IQClient, IQError

PROFILE = "com.cisco.iq.assistant"

USE_CASES = {
    "importance": (
        "Find one physical asset with role Access and importance CRITICAL and propose "
        "overriding its importance to HIGH."
    ),
    "resourcegroup": (
        "Create a resource group named 'Critical Access Switches' for physical assets with "
        "importance CRITICAL and role Access, so that reports and Viewer keys can be scoped to it."
    ),
}


def invoke(iq: IQClient, prompt: str, interactive: bool = True) -> dict:
    body: dict[str, Any] = {"profile": PROFILE, "prompt": prompt}
    if interactive:
        body.update(approvalMode="INTERACTIVE", state={"mode": "RUN"})
    return iq.post("/api/ai/v1/invoke", json=body)


def approval_block(envelope: dict) -> dict | None:
    """The paused operation call, or None when the run completed without needing approval."""
    blocks = envelope.get("blocks") or []
    if blocks and blocks[-1].get("_type") == "ai.approvalBlock":
        return blocks[-1]
    return None


def show(envelope: dict) -> None:
    for block in envelope.get("blocks", []):
        if block.get("_type") == "ai.textBlock":
            print(block["text"])


def describe(block: dict) -> str:
    target = block.get("targetName") or block.get("targetId") or "-"
    return (
        f"The agent wants to run {block.get('action')} on {target}\n  arguments: {json.dumps(block.get('arguments'))}"
    )


def decide(block: dict, decision: str = "ask", ask: Callable[[str], str] = input) -> dict:
    """Return the resume decision. 'ask' puts the proposal in front of a person."""
    print(describe(block))
    if decision == "ask":
        answer = ask("Approve? [y/N] ").strip().lower()
        decision = "approve" if answer in ("y", "yes") else "deny"
    if decision == "approve":
        return {"type": "APPROVE"}
    return {"type": "DENY", "reason": "Not approved by the operator; leave the current value unchanged."}


def run(iq: IQClient, prompt: str, decision: str = "ask", ask: Callable[[str], str] = input) -> dict:
    envelope = invoke(iq, prompt)
    block = approval_block(envelope)
    if block is None:
        show(envelope)
        return envelope
    result = iq.post(
        "/api/ai/v1/resume",
        json={
            "runId": envelope["runId"],
            "resumeToken": block["resumeToken"],
            "decision": decide(block, decision, ask),
        },
    )
    show(result)
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("usecase", choices=sorted(USE_CASES))
    ap.add_argument("--decision", choices=["ask", "approve", "deny"], default="ask")
    ap.add_argument(
        "--propose-only", action="store_true", help="default approval mode: print the proposal, change nothing"
    )
    args = ap.parse_args()
    try:
        with IQClient(timeout=180) as iq:
            if args.propose_only:
                show(invoke(iq, USE_CASES[args.usecase], interactive=False))
            else:
                run(iq, USE_CASES[args.usecase], args.decision)
    except IQError as err:
        raise SystemExit(f"IQ API error: {err}") from err
