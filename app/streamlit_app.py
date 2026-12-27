from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import streamlit as st

from voice_agent.agents import CALLING_PROMPT, transcribe_audio
from voice_agent.config import build_chat_model, build_embeddings, configure_langsmith, get_settings
from voice_agent.db import MongoRepository, PostgresRepository
from voice_agent.graph import build_voice_agent_graph, run_visit_workflow
from voice_agent.rag import FAQKnowledgeBase
from voice_agent.scenarios import EIGHT_TEST_CASES, run_all_8_test_cases

st.set_page_config(page_title="Shramii Voice AI Agent", layout="wide")
st.title("Shramii — Home Appliance Repair Voice AI Agent")

settings = get_settings()
configure_langsmith(settings)
pg_repo = PostgresRepository(settings.database_url)
mongo_repo = MongoRepository(settings.mongodb_uri, settings.mongodb_db_name)


def _get_llm_and_kb():
    llm = build_chat_model(settings)
    kb = FAQKnowledgeBase(
        Path("data/faq_and_pricing.md"),
        embeddings=build_embeddings(settings),
        llm=llm,
    )
    return llm, kb


with st.sidebar:
    st.header("System Controls")
    st.caption(f"LLM Provider: `{settings.llm_provider}` | Mock LLM: `{settings.use_mock_llm}`")
    if st.button("Initialize / Reset Mock Data (10 Visits, 3 Techs, 4 Waitlist)"):
        tomorrow = date.today() + timedelta(days=1)
        pg_repo.init_schema(Path("db/schema.sql"))
        pg_repo.seed_mock_data(Path("data/mock_seed.json"), schedule_date=tomorrow)
        mongo_repo.reset_collections()
        st.success("Databases initialized and seeded cleanly.")

    if st.button("Run All 8 Assignment Test Cases"):
        llm, kb = _get_llm_and_kb()
        res = run_all_8_test_cases(pg_repo, mongo_repo, kb, llm)
        st.session_state["batch_results"] = res
        st.success("Completed all 8 test cases!")

left, right = st.columns([1.05, 1.15], gap="large")

with left:
    st.subheader("Interactive Customer Call Simulator")
    preset_options = ["Custom Call"] + [f"Case {c['case_number']}: {c['title']}" for c in EIGHT_TEST_CASES]
    chosen_preset = st.selectbox("Load Test Case Preset or Custom Visit", preset_options)

    default_visit = "V1"
    default_dtmf = "1"
    default_text = ""
    if chosen_preset != "Custom Call":
        idx = preset_options.index(chosen_preset) - 1
        preset = EIGHT_TEST_CASES[idx]
        default_visit = preset["visit_id"]
        default_dtmf = str(preset["dtmf_input"])
        default_text = preset["user_utterance"] or ""

    if st.session_state.get("last_preset") != chosen_preset:
        st.session_state["last_preset"] = chosen_preset
        st.session_state["user_text_input"] = default_text

    visit_id = st.selectbox(
        "Visit ID",
        [f"V{i}" for i in range(1, 11)],
        index=[f"V{i}" for i in range(1, 11)].index(default_visit),
    )
    st.info(f"**Calling Agent Prompt:** {CALLING_PROMPT}")

    dtmf_choices = ["1", "2", "3", "7", "no_answer"]
    dtmf_idx = dtmf_choices.index(default_dtmf) if default_dtmf in dtmf_choices else 0
    dtmf_input = st.radio("Customer Keypad (DTMF)", dtmf_choices, index=dtmf_idx, horizontal=True)

    user_text = st.text_area(
        "Customer Reply (English, Hindi, or Hinglish)",
        key="user_text_input",
        placeholder="e.g. मेरी वाशिंग मशीन का पानी नहीं निकल रहा, राम मंदिर के पास, सुबह 11 से 1 बजे",
    )

    audio_file = st.audio_input("Or record voice message (optional speech-to-text)")
    if audio_file is not None and st.button("Transcribe Audio"):
        try:
            transcript = transcribe_audio(audio_file.getvalue(), "audio/wav", settings)
            st.session_state["user_text_input"] = transcript
            st.rerun()
        except Exception as exc:
            st.error(f"Transcription error: {exc}")

    final_utterance = user_text.strip() or None

    if st.button("Execute Call Through LangGraph", type="primary"):
        try:
            ctx = pg_repo.get_visit_context(visit_id)
            if ctx.get("do_not_call"):
                st.warning(f"Blocked: {ctx['customer_name']} is marked Do-Not-Call (DND).")
            else:
                llm, kb = _get_llm_and_kb()
                graph = build_voice_agent_graph(pg_repo, mongo_repo, kb, llm)
                out = run_visit_workflow(
                    graph,
                    {**ctx, "dtmf_input": dtmf_input, "user_utterance": final_utterance},
                    run_name=f"streamlit-{visit_id}",
                )
                st.session_state["last_output"] = out
        except Exception as exc:
            st.error(f"Execution failed: {exc}")

    if "last_output" in st.session_state:
        out = st.session_state["last_output"]
        st.markdown(f"**Agent Reply:** {out.get('agent_reply')}")
        st.markdown(f"**Decision Reason:** {out.get('decision_reason')}")
        st.markdown(f"**Human Handoff:** `{out.get('human_handoff')}`")
        if out.get("extracted_details"):
            st.json(out["extracted_details"])
        if out.get("rag_result"):
            st.json(out["rag_result"])

with right:
    st.subheader("PostgreSQL — Tomorrow's Schedule by Technician")
    try:
        schedule = pg_repo.get_tomorrow_schedule_by_technician()
        st.dataframe(schedule, use_container_width=True)
        status_data = pg_repo.get_all_visits_and_waitlist()
        st.subheader("Waiting List")
        st.dataframe(status_data["waitlist"], use_container_width=True)
    except Exception as exc:
        st.warning(f"PostgreSQL unavailable: {exc}")

    st.subheader("MongoDB — Cases Sent to Human (`human_handoff: true`)")
    try:
        handoffs = mongo_repo.get_human_handoff_cases()
        st.json(handoffs)
        sample = mongo_repo.get_sample_document("call_transcripts")
        with st.expander("Latest Saved Transcript Document"):
            st.code(json.dumps(sample or {}, indent=2, default=str), language="json")
    except Exception as exc:
        st.warning(f"MongoDB unavailable: {exc}")

if "batch_results" in st.session_state:
    st.divider()
    st.subheader("8 Test Cases Summary")
    st.dataframe(
        [
            {
                "Case": f"Case {r['case_number']}",
                "Scenario": r["title"],
                "Visit": r["visit_id"],
                "Outcome": r["call_outcome"],
                "Human Handoff": r["human_handoff"],
                "Decision Reason": r["decision_reason"],
            }
            for r in st.session_state["batch_results"]
        ],
        use_container_width=True,
    )
