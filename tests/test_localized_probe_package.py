"""The exact probe stays reviewable and cannot turn missing identity into authority."""
import json
import shutil

import pytest
from pydantic import ValidationError

from scripts import prepare_localized_probe as probe
from services.execution_scope import ExecutionScope, payload_hash


def _artifacts():
    return {name: json.loads(value) for name, value in probe.artifacts().items()}


def test_frozen_bundle_reproduces_without_mutating_files(monkeypatch):
    monkeypatch.setenv("LIVE", "false")
    paths = list(probe.BUNDLE.iterdir())
    before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}
    for name, content in probe.artifacts().items():
        assert (probe.BUNDLE / name).read_text(encoding="utf-8") == content
    assert {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths} == before


def test_exact_payload_has_no_hidden_action_and_scope_is_unusable(monkeypatch):
    monkeypatch.setenv("LIVE", "false")
    bundle = _artifacts()
    payload = bundle["publication-payload.json"]
    assert len(payload["text"]) == 253
    assert payload == {"text": (probe.BUNDLE / "post.txt").read_text(encoding="utf-8"),
        "kind": "post", "in_reply_to": None, "quote_to": None, "media_ids": []}
    request = bundle["approval-request.json"]
    assert request["status"] == "pending"
    assert request["approved_digest"] == ""
    assert request["payload"]["execution_scope"] is None
    assert request["payload"]["cost_attestation"] is None
    assert request["payload"]["execution_payload"] == payload
    assert "publication_payload" not in request["payload"]
    scope = request["payload"]["scope_template"]
    assert scope["payload_sha256"] == payload_hash(payload)
    assert scope["maximum_uses"] == 1
    assert scope["max_cost"] == 0.0
    assert scope["platform"] == "x"
    for missing in ("account_id", "account_lane_id", "target", "valid_from", "expires_at"):
        assert scope[missing] is None
    with pytest.raises(ValidationError):
        ExecutionScope.model_validate(scope)
    assert bundle["capability-grant-request.json"]["status"] == "NOT_MINTED"
    assert bundle["preflight.json"]["identity_gate"] == "UNKNOWN"
    assert bundle["preflight.json"]["execution_ready"] is False
    assert bundle["preflight.json"]["cost_attestation"] == "MISSING"
    assert bundle["preflight.json"]["pricing_reference"] is None
    assert bundle["preflight.json"]["runtime_approval_queue_written"] is False


def test_planned_result_and_projection_do_not_fabricate_evidence(monkeypatch):
    monkeypatch.setenv("LIVE", "false")
    bundle = _artifacts()
    result = bundle["planned-validation-result.json"]
    assert all(value is None for value in result["measured_outcomes"].values())
    assert result["raw_evidence_refs"] == []
    for field in ("evidence_tier", "evidence_quality", "result_classification",
                  "observation_window_start", "observation_window_end", "capability_grant_id"):
        assert result[field] is None
    assert result["attest_external_evidence"] is False
    assert result["metadata"]["mode"] == "unknown"
    assert result["metadata"]["evidence_origin"] == "unknown"
    assert result["metadata"]["external"] is None
    assert result["metadata"]["evidence_verified"] is None
    assert result["metadata"]["operator_review_status"] == "pending"
    assert result["metadata"]["template_only"] is True
    assert result["metadata"]["external_experiment_executed"] is False
    assert result["metadata"]["learning_arm"] == "POST_PROPOSAL"
    preview = bundle["episode-preview.json"]
    assert preview["loop_closed"] is False
    assert preview["canonical_runtime_records_imported"] is False
    assert preview["underwriting_verdict"] == "defer"
    assert len({critic["critic_type"] for critic in preview["critic_outputs"]}) == 6
    assert "external_outcome_evidence" in preview["missing_stages"]
    assert bundle["source-signal.json"]["public_signal_observed"] is False


@pytest.mark.parametrize("tamper", ["content", "coordinated_content", "assessment", "underwriting_input"])
def test_changed_review_artifact_is_rejected(tmp_path, monkeypatch, tamper):
    monkeypatch.setenv("LIVE", "false")
    copied = tmp_path / "bundle"
    shutil.copytree(probe.BUNDLE, copied)
    monkeypatch.setattr(probe, "BUNDLE", copied)
    if tamper == "underwriting_input":
        path = copied / "specification.json"
        spec = json.loads(path.read_text())
        spec["testable_hypothesis"] = "An altered hypothesis never evaluated by WMI"
        path.write_text(json.dumps(spec))
    elif tamper == "assessment":
        path = copied / "venture-assessment.json"
        assessment = json.loads(path.read_text())
        assessment["opportunity_score"] = 0.99
        path.write_text(json.dumps(assessment))
    else:
        text = (copied / "post.txt").read_text(encoding="utf-8").replace("urgencia", "sorpresa")
        (copied / "post.txt").write_text(text, encoding="utf-8")
        if tamper == "coordinated_content":
            path = copied / "specification.json"
            spec = json.loads(path.read_text())
            spec["exact_content"] = text
            path.write_text(json.dumps(spec))
    with pytest.raises(ValueError, match="mismatch|changed after review"):
        probe.artifacts()


def test_armed_preparation_refuses_without_disarming_or_writing(monkeypatch):
    monkeypatch.setenv("LIVE", "true")
    before = {path.name: path.read_bytes() for path in probe.BUNDLE.iterdir()}
    with pytest.raises(ValueError, match="refuses an armed environment"):
        probe.artifacts()
    import os
    assert os.environ["LIVE"] == "true"
    assert {path.name: path.read_bytes() for path in probe.BUNDLE.iterdir()} == before
