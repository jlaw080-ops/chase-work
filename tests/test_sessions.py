from chase.ingest import normalize
from chase.sessions import board, is_oneoff_shape, mark_collected, pending, scan_plan, upsert
from tests.conftest import raw_session


def test_upsert_new_then_changed(store):
    a = normalize(raw_session(id="session_A", updated_at="2026-11-24T03:00:00Z"))
    assert upsert(store, [a], "2026-11-25T00:00:00Z") == {"new": 1, "changed": 0}
    store.sessions["session_A"].update(placement="work", work_id="w0001", confirmed=True,
                                       collected_updated_at="2026-11-24T03:00:00Z")
    a2 = normalize(raw_session(id="session_A", updated_at="2026-11-25T05:00:00Z", title="새 제목"))
    assert upsert(store, [a2], "2026-11-26T00:00:00Z") == {"new": 0, "changed": 1}
    s = store.sessions["session_A"]
    assert (s["title"], s["work_id"], s["confirmed"], s["first_seen"]) == ("새 제목", "w0001", True, "2026-11-25T00:00:00Z")


def test_upsert_same_record_twice_counts_nothing(store):
    a = normalize(raw_session(id="session_A"))
    upsert(store, [a], "x")
    assert upsert(store, [a, a], "y") == {"new": 0, "changed": 0}


def test_upsert_keeps_newer_when_older_page_arrives(store):
    upsert(store, [normalize(raw_session(id="session_A", updated_at="2026-11-25T05:00:00Z"))], "x")
    upsert(store, [normalize(raw_session(id="session_A", updated_at="2026-11-24T03:00:00Z"))], "x")
    assert store.sessions["session_A"]["updated_at"] == "2026-11-25T05:00:00Z"


def test_pending_and_mark_collected(store):
    upsert(store, [normalize(raw_session(id="session_A")), normalize(raw_session(id="session_B"))], "x")
    store.sessions["session_B"]["placement"] = "ignored"
    assert [s["id"] for s in pending(store)] == ["session_A"]
    mark_collected(store, "session_A")
    assert pending(store) == []


def test_pending_oldest_first(store):
    upsert(store, [normalize(raw_session(id="s_new", updated_at="2026-11-25T05:00:00Z")),
                   normalize(raw_session(id="s_old", updated_at="2026-11-20T05:00:00Z"))], "x")
    assert [s["id"] for s in pending(store)] == ["s_old", "s_new"]


def test_board_groups_and_hides_archived(store):
    upsert(store, [
        normalize(raw_session(id="s1", status_bucket="SESSION_STATUS_BUCKET_BLOCKED")),
        normalize(raw_session(id="s2", status_bucket="SESSION_STATUS_BUCKET_WORKING")),
        normalize(raw_session(id="s3", updated_at="2026-11-24T03:00:00Z")),   # COMPLETED, 2일 전
        normalize(raw_session(id="s4", updated_at="2026-11-10T03:00:00Z")),   # COMPLETED, 오래됨
        normalize(raw_session(id="s5", status_bucket="SESSION_STATUS_BUCKET_BLOCKED",
                              session_status="SESSION_STATUS_ARCHIVED")),
    ], "x")
    b = board(store, "2026-11-26")
    assert list(b) == ["답 기다림", "작업 중", "검토 준비", "오류", "최근 끝남"]
    assert [s["id"] for s in b["답 기다림"]] == ["s1"] and [s["id"] for s in b["최근 끝남"]] == ["s3"]
    assert [s["id"] for s in b["작업 중"]] == ["s2"] and b["검토 준비"] == [] and b["오류"] == []


def test_is_oneoff_shape():
    assert is_oneoff_shape(normalize(raw_session())) is True
    assert is_oneoff_shape(normalize(raw_session(title="제안서 (fork)"))) is False
    assert is_oneoff_shape(normalize(raw_session(updated_at="2026-11-26T03:00:00Z"))) is False
    assert is_oneoff_shape(normalize(raw_session(status_bucket="SESSION_STATUS_BUCKET_BLOCKED"))) is False


def test_scan_plan(store):
    assert scan_plan(store, "2026-11-26") == {"mode": "full"}
    store.meta["last_full_scan"] = "2026-11-22"
    assert scan_plan(store, "2026-11-26") == {"mode": "recent", "recent_days": 60}
    assert scan_plan(store, "2026-11-29") == {"mode": "full"}


def test_upsert_remembers_last_run_that_saw_the_session_quiet(store):
    upsert(store, [normalize(raw_session(id="session_A", updated_at="2026-11-01T03:00:00Z"))], "x")
    mark_collected(store, "session_A")
    upsert(store, [normalize(raw_session(id="session_A", updated_at="2026-11-21T03:00:00Z"))], "x",
           last_run_at="2026-11-20T18:17:00Z")
    assert store.sessions["session_A"]["quiet_until"] == "2026-11-20T18:17:00Z"
    upsert(store, [normalize(raw_session(id="session_A", updated_at="2026-11-23T03:00:00Z"))], "x",
           last_run_at="2026-11-22T18:17:00Z")                      # 아직 기록하지 않은 채 또 움직임
    assert store.sessions["session_A"]["quiet_until"] == "2026-11-20T18:17:00Z"
    mark_collected(store, "session_A")
    assert "quiet_until" not in store.sessions["session_A"]
