"""Streamlit UI tests via AppTest. The live test needs an API key and RUN_LIVE=1 (costs a few cents)."""
import os
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from team import clean_answer

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def load_sample(name: str = "sales_2026.csv") -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert at.info, "start screen should ask for data"
    at.sidebar.selectbox[0].select(name).run()
    at.sidebar.button[0].click().run()
    return at


def test_start_screen_and_sample_load() -> None:
    at = load_sample()
    assert not at.exception
    assert not at.info, "info message should be gone once data is loaded"
    assert at.session_state["df"].shape == (12480, 9)
    assert (at.session_state["work_dir"] / "data.csv").exists()


def test_messy_sample_loads() -> None:
    at = load_sample("sales_messy.csv")
    assert not at.exception
    assert at.session_state["df"]["discount"].iloc[0].endswith("%")


@pytest.mark.skipif(os.getenv("RUN_LIVE") != "1", reason="live LLM test: set RUN_LIVE=1")
def test_live_question_through_ui() -> None:
    at = load_sample()
    at.chat_input[0].set_value(
        "Which category had the biggest revenue drop in September vs August, "
        "and which region caused most of it?").run(timeout=600)
    assert not at.exception
    answer = at.session_state["answer"]
    assert answer, f"no approved answer; log tail: {at.session_state['log'][-2:]}"
    assert "Electronics" in answer and "South" in answer, answer
    assert answer.startswith("##### ANSWER") and "APPROVED" not in answer
    assert any("ANSWER" in m.value for m in at.markdown)
    assert list(at.session_state["work_dir"].glob("*.png"))
    assert (at.session_state["work_dir"] / "analysis.py").exists()
    at.button[0].click().run()  # human approval
    assert at.success and at.session_state["approved"]


def test_clean_answer_formats_and_strips() -> None:
    raw = ("1. checks ok\nANSWER\nRunning Shoes led with Rs 5.16 lakh, a very long sentence "
           "that must wrap.\n\nFILES\na.png | analysis.py\n\nAPPROVED")
    out = clean_answer(raw)
    assert out.startswith("##### ANSWER") and "checks ok" not in out
    assert "##### FILES" in out and "APPROVED" not in out
