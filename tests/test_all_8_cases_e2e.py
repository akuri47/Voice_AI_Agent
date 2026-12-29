from pathlib import Path

from tests.fakes import create_seeded_repos
from voice_agent.config import Settings, build_chat_model
from voice_agent.rag.faq_retriever import FAQKnowledgeBase
from voice_agent.scenarios import EIGHT_TEST_CASES, format_test_case_report, run_all_8_test_cases


def test_all_8_assignment_test_cases_end_to_end():
    pg_repo, mongo_repo, state, _ = create_seeded_repos()
    llm = build_chat_model(Settings(_env_file=None, use_mock_llm=True))
    faq_kb = FAQKnowledgeBase(Path("data/faq_and_pricing.md"))

    assert len(EIGHT_TEST_CASES) == 8
    results = run_all_8_test_cases(pg_repo, mongo_repo, faq_kb, llm)
    assert len(results) == 8

    by_case = {r["case_number"]: r for r in results}

    # Case 1: Presses 7 -> saved as wrong_key + prompted with valid options
    assert by_case[1]["call_outcome"] == "wrong_key"
    assert "1" in by_case[1]["agent_reply"]

    # Case 2: Does not answer -> saved as no_answer + marked unconfirmed + human callback
    assert by_case[2]["call_outcome"] == "no_answer"
    assert by_case[2]["human_handoff"] is True
    assert state["visits"][by_case[2]["visit_id"]]["status"] == "unconfirmed"

    # Case 3: Presses 1, then "Actually, I will not be home" -> cancelled + waitlist promoted
    assert by_case[3]["call_outcome"] == "cancelled"
    assert by_case[3]["decision_result"]["waitlist_promoted_id"] is not None

    # Case 4: "Come sometime after lunch, maybe" -> ambiguous time -> human handoff
    assert by_case[4]["extracted_details"]["is_time_ambiguous"] is True
    assert by_case[4]["human_handoff"] is True

    # Case 5: Requests slot already full -> prevented double booking + alternatives offered
    assert by_case[5]["human_handoff"] is True
    assert by_case[5]["decision_result"]["alternatives_offered"]

    # Case 6: Burning smell -> urgent safety -> unplug advice + human handoff
    assert by_case[6]["extracted_details"]["is_urgent_safety"] is True
    assert by_case[6]["human_handoff"] is True

    # Case 7: "How much will the repair cost?" -> RAG unknown -> human handoff
    assert by_case[7]["rag_result"]["found"] is False
    assert by_case[7]["human_handoff"] is True

    # Case 8: "Do not call me again" -> DND marked in PostgreSQL
    assert by_case[8]["call_outcome"] == "dnd_opt_out"
    cust_id = by_case[8]["customer_id"]
    assert state["customers"][cust_id]["do_not_call"] is True

    # Verify demo queries & report generation
    schedule = pg_repo.get_tomorrow_schedule_by_technician()
    assert len(schedule) >= 1
    handoffs = mongo_repo.get_human_handoff_cases()
    assert len(handoffs) >= 4
    report = format_test_case_report(results, schedule, handoffs, mongo_repo.get_sample_document())
    assert "Case 1" in report and "Case 8" in report
