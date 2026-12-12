"""Offline tests for the example scripts (no network)."""

from typing import cast

from iq_api import IQClient


def test_report_estate_summarizes_and_writes_csv(tmp_path):
    import report_estate

    class FakeIQ:
        def list(self, path, limit=None, **params):
            assert params["select"] == report_estate.FIELDS
            return [
                {"id": "1", "model": "A", "serial": "S1", "status": "LATEST_INSTALLED"},
                {"id": "2", "model": "B", "serial": "S2", "status": "OUTDATED"},
                {"id": "3", "model": "A", "serial": "S3", "status": "OUTDATED"},
            ]

    rows, by_status = report_estate.build_report(cast(IQClient, FakeIQ()))
    assert by_status == {"OUTDATED": 2, "LATEST_INSTALLED": 1}
    out = tmp_path / "e.csv"
    report_estate.write_csv(rows, out)
    assert out.read_text().splitlines()[0] == "id,model,serial,status,softwareVersion"
    assert len(out.read_text().splitlines()) == 4


class _FakeAI:
    def __init__(self, envelopes):
        self.envelopes, self.calls = list(envelopes), []

    def post(self, path, json=None, **params):
        self.calls.append((path, json))
        return self.envelopes.pop(0)


PAUSED = {
    "runId": "r-1",
    "invocationId": "i-1",
    "blocks": [
        {"_type": "ai.textBlock", "text": "I propose a change."},
        {
            "_type": "ai.approvalBlock",
            "action": "asset.physicalAsset.update",
            "targetName": "sw1",
            "arguments": {"criticality": {"overriddenImportance": "HIGH"}},
            "resumeToken": "approval-7",
        },
    ],
}
DONE = {"invocationId": "i-1", "blocks": [{"_type": "ai.textBlock", "text": "done"}]}


def test_ai_review_deny_sends_reason_and_resume_token():
    import ai_review

    iq = _FakeAI([PAUSED, DONE])
    ai_review.run(cast(IQClient, iq), "p", decision="deny")
    assert iq.calls[0][1]["approvalMode"] == "INTERACTIVE" and iq.calls[0][1]["state"] == {"mode": "RUN"}
    path, body = iq.calls[1]
    assert path == "/api/ai/v1/resume" and body["resumeToken"] == "approval-7" and body["runId"] == "r-1"
    assert body["decision"]["type"] == "DENY" and body["decision"]["reason"]


def test_ai_review_ask_approves_only_on_yes():
    import ai_review

    block = ai_review.approval_block(PAUSED)
    assert block is not None
    assert ai_review.decide(block, "ask", ask=lambda _: "y") == {"type": "APPROVE"}
    assert ai_review.decide(block, "ask", ask=lambda _: "")["type"] == "DENY"


def test_ai_review_no_pause_means_no_resume():
    import ai_review

    iq = _FakeAI([DONE])
    ai_review.run(cast(IQClient, iq), "p")
    assert len(iq.calls) == 1
