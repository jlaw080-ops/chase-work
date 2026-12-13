import pytest

from chase.ledger import create_work, log_manual, log_session
from chase.timeline import GAP_DAYS, STALL_DAYS, done_candidates, gaps, is_stalled, last_activity, started


def work(dates, status="진행 중", created="2026-10-01"):
    return {"id": "w0001", "status": status, "created": created,
            "log": [{"date": d, "session_id": "session_A", "source": "session", "summary": ""} for d in dates]}


@pytest.fixture
def seeded_store_with_two_stalled_works(seeded):
    """w0001의 마지막 세션은 COMPLETED, w0002의 마지막 세션은 BLOCKED. 둘 다 11월에 멈췄다."""
    a = create_work(seeded, "끝난 듯한 일", "ALPHA", today="2026-11-01")
    b = create_work(seeded, "답을 기다리는 일", "ALPHA", today="2026-11-01")
    log_session(seeded, "session_A", "마무리", work_id=a)
    seeded.sessions["session_B"]["bucket"] = "BLOCKED"
    log_session(seeded, "session_B", "질문 남김", work_id=b)
    return seeded


def test_thresholds():
    assert (GAP_DAYS, STALL_DAYS) == (7, 14)


def test_gaps_threshold():
    assert gaps(work(["2026-11-01", "2026-11-07", "2026-11-08", "2026-11-20"])) == [
        {"from": "2026-11-08", "to": "2026-11-20", "days": 12}]
    assert gaps(work(["2026-11-01", "2026-11-08"])) == [{"from": "2026-11-01", "to": "2026-11-08", "days": 7}]


def test_gaps_ignore_repeated_days():
    assert gaps(work(["2026-11-01", "2026-11-01", "2026-11-02"])) == []


def test_started_last_empty():
    assert started(work([])) is None and last_activity(work([])) is None
    assert last_activity(work(["2026-11-03", "2026-11-01"])) == "2026-11-03"
    assert started(work(["2026-11-03", "2026-11-01"])) == "2026-11-01"


def test_is_stalled():
    assert is_stalled(work(["2026-11-01"]), "2026-11-15") is True
    assert is_stalled(work(["2026-11-01"]), "2026-11-14") is False
    assert is_stalled(work(["2026-11-01"], status="보류"), "2026-12-30") is False
    assert is_stalled(work([], created="2026-11-01"), "2026-11-15") is True


def test_done_candidates_needs_finished_session(seeded_store_with_two_stalled_works):
    assert done_candidates(seeded_store_with_two_stalled_works, "2026-12-13") == ["w0001"]


def test_done_candidates_manual_last_entry_counts(seeded_store_with_two_stalled_works):
    s = seeded_store_with_two_stalled_works
    log_manual(s, "w0002", "2026-11-25", "전화로 마무리")
    assert done_candidates(s, "2026-12-13") == ["w0001", "w0002"]
    assert done_candidates(s, "2026-12-08") == ["w0001"]      # w0002는 아직 13일째


def test_done_candidates_skip_cards_without_any_record(seeded):
    create_work(seeded, "아직 손도 안 댄 일", "ALPHA", today="2026-11-01")
    assert done_candidates(seeded, "2026-12-13") == []


def test_span_entries_set_start_and_fill_gaps():
    w = work(["2026-11-01", "2026-11-20"])
    w["log"][1]["since"] = "2026-11-05"                 # 11/05~11/20 사이에 이어서 한 세션
    assert started(w) == "2026-11-01" and gaps(w) == []
    w["log"][0]["since"] = "2026-10-20"
    assert started(w) == "2026-10-20" and last_activity(w) == "2026-11-20"
    w["log"][1]["since"] = "2026-11-12"
    assert gaps(w) == [{"from": "2026-11-01", "to": "2026-11-12", "days": 11}]
