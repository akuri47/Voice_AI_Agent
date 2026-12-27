import json
from pathlib import Path

import pytest

from voice_agent.config import Settings, build_chat_model, build_embeddings, get_settings
from voice_agent.schemas import (
    CallResponseType,
    DecisionResult,
    ExtractedVisitDetails,
    RAGResult,
    SlotEnum,
    VisitIntent,
)


def test_settings_defaults_load_cleanly():
    settings = Settings(_env_file=None, use_mock_llm=True)
    assert settings.llm_provider == "openai"
    assert settings.mongodb_db_name == "shramii_voice_agent"
    assert settings.use_mock_llm is True


def test_build_chat_model_force_error_raises():
    settings = Settings(_env_file=None, use_mock_llm=True)
    model = build_chat_model(settings=settings, force_error=True)
    with pytest.raises(RuntimeError, match="Simulated LLM failure"):
        model.invoke("hello")


def test_build_embeddings_returns_none_in_mock_mode():
    settings = Settings(_env_file=None, use_mock_llm=True)
    assert build_embeddings(settings=settings) is None


def test_extracted_visit_details_validates_canonical_slot():
    obj = ExtractedVisitDetails(
        language_detected="hi",
        intent=VisitIntent.CONFIRM,
        appliance_type="Washing Machine",
        appliance_problem="Drainage blocked",
        address_landmark="Near Ram Mandir",
        preferred_time_slot="11:00-13:00",
    )
    assert obj.preferred_time_slot == SlotEnum.MIDDAY
    assert obj.is_time_ambiguous is False
    assert obj.is_urgent_safety is False


def test_finetuning_jsonl_has_10_valid_multilingual_examples():
    jsonl_path = Path("data/finetuning_samples.jsonl")
    assert jsonl_path.exists(), "data/finetuning_samples.jsonl must exist"
    lines = [ln for ln in jsonl_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 10

    languages = set()
    intents = set()
    for idx, line in enumerate(lines, start=1):
        row = json.loads(line)
        assert "messages" in row and len(row["messages"]) == 3, f"Line {idx} must have 3 chat messages"
        assert [m["role"] for m in row["messages"]] == ["system", "user", "assistant"]
        parsed = ExtractedVisitDetails.model_validate_json(row["messages"][2]["content"])
        languages.add(parsed.language_detected)
        intents.add(parsed.intent)

    assert {"en", "hi"}.issubset(languages)
    assert {VisitIntent.CONFIRM, VisitIntent.RESCHEDULE, VisitIntent.CANCEL, VisitIntent.DND_OPT_OUT}.issubset(intents)


def test_decision_result_requires_non_empty_reason():
    res = DecisionResult(
        action="ASSIGNED",
        final_status="confirmed",
        assigned_technician_id="T1",
        assigned_slot=SlotEnum.MORNING,
        human_handoff=False,
        decision_reason="Assigned T1 for confirmed 09:00-11:00 AC visit.",
    )
    assert res.decision_reason.strip()
    assert res.human_handoff is False
