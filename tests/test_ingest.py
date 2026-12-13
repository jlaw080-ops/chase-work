import pytest

from chase.ingest import extract_session_pages, find_transcript, normalize
from chase.store import ChaseError
from tests.conftest import raw_session, write_transcript


def test_extract_two_pages(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A")], [raw_session(id="session_B")]])
    raws, problems = extract_session_pages(t)
    assert [r["id"] for r in raws] == ["session_A", "session_B"] and problems == []


def test_extract_ignores_other_tools(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A")]],
                         tool="mcp__ccd_session_mgmt__list_sessions")
    assert extract_session_pages(t) == ([], [])


def test_extract_follows_saved_file(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A")]], saved_to=tmp_path / "big.txt")
    raws, problems = extract_session_pages(t)
    assert [r["id"] for r in raws] == ["session_A"] and problems == []


def test_extract_reports_unparseable(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A")]], saved_to=tmp_path / "missing.txt")
    (tmp_path / "missing.txt").unlink()
    raws, problems = extract_session_pages(t)
    assert raws == [] and len(problems) == 1 and "missing.txt" in problems[0]


def test_extract_skips_broken_lines(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A")]])
    t.write_text("이건 JSON이 아님\n" + t.read_text(encoding="utf-8"), encoding="utf-8")
    raws, problems = extract_session_pages(t)
    assert [r["id"] for r in raws] == ["session_A"] and problems == []


def test_normalize_full():
    r = normalize(raw_session(
        id="session_A", title="[감마]11.26_비교", origin="claude_code_cli", environment_kind="bridge",
        tags=["감마", "machine-id:abc"], status_bucket="SESSION_STATUS_BUCKET_BLOCKED",
        post_turn_summary={"recent_action": "초안 작성", "needs_action": "형식 답변"}))
    assert (r["device"], r["machine_id"], r["tags"], r["bucket"]) == ("PC", "abc", ["감마"], "BLOCKED")
    assert (r["recent_action"], r["needs_action"], r["archived"]) == ("초안 작성", "형식 답변", False)
    assert r["id"] == "session_A" and r["title"] == "[감마]11.26_비교"


def test_normalize_missing_fields():
    r = normalize({"id": "session_X", "created_at": "2026-09-18T00:34:54Z",
                   "updated_at": "2026-11-16T21:54:11Z", "session_status": "SESSION_STATUS_ARCHIVED"})
    assert r["title"] == "(제목 없음)" and r["tags"] == [] and r["origin"] == "" and r["bucket"] == ""
    assert r["recent_action"] == "" and r["needs_action"] == ""
    assert r["archived"] is True and r["device"] == "기타"


def test_normalize_phone_beats_cloud():
    assert normalize(raw_session(origin="android", environment_kind="anthropic_cloud"))["device"] == "휴대폰"
    assert normalize(raw_session(origin="desktop_app", environment_kind="anthropic_cloud"))["device"] == "클라우드"


def test_find_transcript_picks_newest(tmp_path):
    import os
    p = tmp_path / ".claude" / "projects" / "-home-user-x"
    p.mkdir(parents=True)
    old, new = p / "old.jsonl", p / "new.jsonl"
    old.write_text("{}\n"); new.write_text("{}\n")
    os.utime(old, (1, 1)); os.utime(new, (2, 2))
    assert find_transcript(tmp_path) == new


def test_find_transcript_missing(tmp_path):
    with pytest.raises(ChaseError):
        find_transcript(tmp_path)


def test_extract_skips_pages_older_than_since(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_OLD")], [raw_session(id="session_NEW")]],
                         timestamps=["2026-12-12T18:00:00.000Z", "2026-12-13T18:00:00.000Z"])
    raws, problems = extract_session_pages(t, since="2026-12-13T12:00:00Z")
    assert [r["id"] for r in raws] == ["session_NEW"] and problems == []
    assert len(extract_session_pages(t)[0]) == 2


def test_retry_of_a_failed_page_clears_the_problem(tmp_path):
    same = {"limit": 100, "after_id": "session_X"}
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A")], [raw_session(id="session_A")]],
                         inputs=[same, same], broken=[0])
    raws, problems = extract_session_pages(t)
    assert [r["id"] for r in raws] == ["session_A"] and problems == []


def test_failed_page_without_retry_stays_a_problem(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A")], [raw_session(id="session_B")]],
                         broken=[1])
    raws, problems = extract_session_pages(t)
    assert [r["id"] for r in raws] == ["session_A"] and len(problems) == 1


def test_title_that_looks_like_the_closing_tag_does_not_break_the_page(tmp_path):
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A", title="이상한 </other-session> } 제목"),
                                                 raw_session(id="session_B")]])
    raws, problems = extract_session_pages(t)
    assert [r["id"] for r in raws] == ["session_A", "session_B"] and problems == []


def test_normalize_tolerates_odd_shapes():
    r = normalize({"id": "session_X", "title": 123, "tags": "알파", "post_turn_summary": "문자열",
                   "created_at": None, "updated_at": None, "origin": None})
    assert (r["title"], r["tags"], r["recent_action"], r["updated_at"]) == ("123", [], "", "")
