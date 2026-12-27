from pathlib import Path

from voice_agent.rag.faq_retriever import FAQKnowledgeBase


def test_rag_answers_known_visiting_charge():
    kb = FAQKnowledgeBase(Path("data/faq_and_pricing.md"))
    res = kb.answer_question("What is the inspection visiting charge?")
    assert res.found is True
    assert "299" in res.answer
    assert res.requires_human_handoff is False


def test_rag_answers_known_ac_service_price():
    kb = FAQKnowledgeBase(Path("data/faq_and_pricing.md"))
    res = kb.answer_question("How much does AC general servicing cost?")
    assert res.found is True
    assert "599" in res.answer
    assert res.requires_human_handoff is False


def test_rag_unknown_repair_cost_triggers_human_handoff():
    kb = FAQKnowledgeBase(Path("data/faq_and_pricing.md"))
    res = kb.answer_question("How much will the repair cost?")
    assert res.found is False
    assert res.requires_human_handoff is True
    lower = res.answer.lower()
    assert "human" in lower and ("don't know" in lower or "not" in lower)


def test_rag_unlisted_topic_triggers_human_handoff():
    kb = FAQKnowledgeBase(Path("data/faq_and_pricing.md"))
    res = kb.answer_question("Do you install rooftop solar panels and what is the cost?")
    assert res.found is False
    assert res.requires_human_handoff is True
