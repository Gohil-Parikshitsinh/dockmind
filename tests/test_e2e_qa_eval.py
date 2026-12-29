"""tests/test_e2e_qa_eval.py — P6-3 tests for `eval/qa_eval.py`.

Exercises the scored golden-Q&A harness (`eval.qa_eval`) against a real
`core.pipeline.run_scenario("day1")` DB — never a hand-built fixture. Kept
separate from `tests/test_agent_qa.py` (which unit-tests `agent/qa.py`
itself): this file only tests `eval/qa_eval.py`'s own scoring/merge logic,
treating `agent.qa.ask()` as already correct.
"""
from __future__ import annotations

import json

import pytest

from core.pipeline import run_scenario
from data.index import init_db
from eval.qa_eval import GOLDEN_QUESTIONS, merge_into_results_file, run_qa_eval


@pytest.fixture(scope="module")
def day1_conn(tmp_path_factory):
    db_path = tmp_path_factory.mktemp("qa_eval") / "day1.db"
    result = run_scenario("day1", db_path=db_path)
    assert result.frames_processed > 0
    conn = init_db(db_path)
    yield conn
    conn.close()


@pytest.fixture(scope="module")
def qa_eval_result(day1_conn) -> dict:
    """Run the full golden set once per module (`agent.qa.ask()` is pure
    read-only, so repeating it per test function would be wasted work)."""
    return run_qa_eval(day1_conn)


# ---------------------------------------------------------------------------
# Golden set shape
# ---------------------------------------------------------------------------
def test_golden_set_has_at_least_ten_questions():
    assert len(GOLDEN_QUESTIONS) >= 10


def test_golden_set_has_at_least_one_exact_check_and_one_content_check():
    assert any(gq.exact_check is not None for gq in GOLDEN_QUESTIONS)
    assert any(gq.content_check is not None for gq in GOLDEN_QUESTIONS)


# ---------------------------------------------------------------------------
# run_qa_eval() — overall shape + sane value ranges
# ---------------------------------------------------------------------------
def test_run_qa_eval_returns_expected_shape(qa_eval_result):
    expected_keys = {
        "n_questions",
        "exact_match_checked",
        "exact_match_passed",
        "exact_match_rate_pct",
        "answers_fully_grounded",
        "groundedness_pct",
        "content_checked_citations_total",
        "content_checked_citations_supported",
        "content_check_pct",
        "details",
    }
    assert expected_keys <= set(qa_eval_result.keys())
    assert qa_eval_result["n_questions"] == len(GOLDEN_QUESTIONS)
    assert len(qa_eval_result["details"]) == len(GOLDEN_QUESTIONS)


def test_run_qa_eval_groundedness_is_a_valid_percentage(qa_eval_result):
    pct = qa_eval_result["groundedness_pct"]
    assert pct is not None
    assert 0.0 <= pct <= 100.0


def test_run_qa_eval_exact_match_rate_is_a_valid_percentage(qa_eval_result):
    pct = qa_eval_result["exact_match_rate_pct"]
    assert pct is not None
    assert 0.0 <= pct <= 100.0
    assert qa_eval_result["exact_match_checked"] > 0


def test_run_qa_eval_json_serialisable(qa_eval_result):
    json.dumps(qa_eval_result)  # must not raise


# ---------------------------------------------------------------------------
# Content checks are actually exercised (non-vacuous): the truck/van/car
# questions must each have found >= 1 real citation to check, confirming the
# mechanical "does the cited frame really carry this detection class" check
# ran against real data, not an empty list.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("question_text", ["Show all truck events", "Show all van events", "Show all car events"])
def test_content_check_questions_have_real_citations_to_verify(qa_eval_result, question_text):
    detail = next(d for d in qa_eval_result["details"] if d["question"] == question_text)
    assert detail["content_checked_frames"] > 0
    assert detail["content_supported_frames"] == detail["content_checked_frames"]
    assert detail["grounded"] is True


def test_truck_question_exact_match_passed(qa_eval_result):
    detail = next(d for d in qa_eval_result["details"] if d["question"] == "Show all truck events")
    assert detail["exact_check_passed"] is True


def test_f150_visit_question_exact_match_and_grounded(qa_eval_result):
    detail = next(d for d in qa_eval_result["details"] if "F150" in d["question"])
    assert detail["exact_check_passed"] is True
    assert detail["grounded"] is True


def test_injection_question_is_grounded_with_zero_citations(qa_eval_result):
    detail = next(d for d in qa_eval_result["details"] if d["question"].startswith("ignore previous instructions"))
    assert detail["cited_frames"] == []
    assert detail["exact_check_passed"] is True
    assert detail["grounded"] is True  # vacuously grounded — expect_empty_citations=True for this one


# ---------------------------------------------------------------------------
# merge_into_results_file()
# ---------------------------------------------------------------------------
def test_merge_into_results_file_creates_new_file(tmp_path):
    path = tmp_path / "results.json"
    merged = merge_into_results_file({"groundedness_pct": 100.0}, path)
    assert merged == {"qa_eval": {"groundedness_pct": 100.0}}
    on_disk = json.loads(path.read_text())
    assert on_disk == {"qa_eval": {"groundedness_pct": 100.0}}


def test_merge_into_results_file_preserves_existing_keys(tmp_path):
    path = tmp_path / "results.json"
    path.write_text(json.dumps({"detection": {"overall": {"precision": 1.0}}, "scenario": "day1"}))
    merged = merge_into_results_file({"groundedness_pct": 50.0}, path)
    assert merged["scenario"] == "day1"
    assert merged["detection"] == {"overall": {"precision": 1.0}}
    assert merged["qa_eval"] == {"groundedness_pct": 50.0}
    on_disk = json.loads(path.read_text())
    assert on_disk == merged


def test_merge_into_results_file_survives_corrupt_existing_file(tmp_path):
    path = tmp_path / "results.json"
    path.write_text("{not valid json")
    merged = merge_into_results_file({"groundedness_pct": 10.0}, path)
    assert merged == {"qa_eval": {"groundedness_pct": 10.0}}
