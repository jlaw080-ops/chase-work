import json

from chase.cli import main
from tests.conftest import raw_session, seed_projects, snapshot, write_transcript

TODAY = "2026-11-26"


def setup(tmp_path, sessions):
    root = tmp_path / "repo"
    seed_projects(root)
    t = write_transcript(tmp_path / "t.jsonl", [sessions])

    def run(*a):
        return main(["--today", TODAY, *a], root=root)
    assert run("ingest", "--transcript", str(t)) == 0
    return root, run


def test_cli_error_changes_nothing(tmp_path, capsys):
    root = tmp_path / "repo"
    seed_projects(root)
    before = snapshot(root)
    assert main(["new-work", "--title", "x", "--project", "없는프로젝트"], root=root) == 1
    err = capsys.readouterr().err
    assert "오류:" in err and "ALPHA" in err and snapshot(root) == before


def test_cli_bad_usage_is_korean_error(tmp_path, capsys):
    root = tmp_path / "repo"
    seed_projects(root)
    assert main(["없는명령"], root=root) == 1
    assert main(["log"], root=root) == 1
    assert capsys.readouterr().err.count("오류:") == 2


def test_new_work_with_session_then_works_and_history(tmp_path, capsys):
    root, run = setup(tmp_path, [raw_session(id="session_A")])
    assert run("new-work", "--title", "제안서 작성", "--project", "alpha", "--session", "session_A",
               "--summary", "초안") == 0
    assert "w0001" in capsys.readouterr().out
    assert run("works", "--find", "제안") == 0
    assert "w0001 · ALPHA · 진행 중 · 제안서 작성" in capsys.readouterr().out
    assert run("history", "w0001") == 0
    assert "「시험 세션」 초안" in capsys.readouterr().out


def test_failed_second_step_saves_nothing(tmp_path, capsys):
    root, run = setup(tmp_path, [raw_session(id="session_A")])
    before = snapshot(root)
    assert run("new-work", "--title", "제안서 작성", "--project", "ALPHA", "--session", "없는세션", "--summary", "x") == 1
    assert snapshot(root) == before


def test_set_status_and_history(tmp_path, capsys):
    root, run = setup(tmp_path, [raw_session(id="session_A")])
    run("new-work", "--title", "제안서 작성", "--project", "ALPHA")
    assert run("set-status", "w0001", "보류") == 1                       # 사유 없음
    assert run("set-status", "w0001", "보류", "--reason", "고객 회신 대기") == 0
    capsys.readouterr()
    run("history", "w0001")
    out = capsys.readouterr().out
    assert "### 보류 기록" in out and f"{TODAY} ~ (계속)" in out and "고객 회신 대기" in out


def test_manual_move_merge_relate_edit(tmp_path, capsys):
    root, run = setup(tmp_path, [raw_session(id="session_A")])
    run("new-work", "--title", "A", "--project", "ALPHA", "--session", "session_A", "--summary", "x")
    run("new-work", "--title", "B", "--project", "ALPHA")
    run("new-work", "--title", "C", "--project", "베타")
    assert run("manual", "w0002", "--summary", "전화 회의") == 0
    assert run("move", "session_A", "w0002") == 0
    assert run("relate", "w0002", "w0003", "--type", "선행", "--evidence", "근거") == 0
    assert run("edit", "w0002", "--add-todo", "표지", "--purpose", "수주") == 0
    assert run("merge", "w0001", "w0002") == 0
    works = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in (root / "data" / "works").glob("*.json")}
    assert set(works) == {"w0002", "w0003"}
    assert [e["date"] for e in works["w0002"]["log"]] == ["2026-11-24", TODAY]
    assert works["w0002"]["todos"] == [{"text": "표지", "done": False}] and works["w0003"]["related"][0]["type"] == "후속"
    capsys.readouterr()
    assert run("flow", "--project", "베타") == 0 and "C (w0003)" in capsys.readouterr().out
    assert run("period", "--from", "2026-11-24", "--to", "2026-11-24") == 0
    assert "A (w0002)" not in capsys.readouterr().out   # 카드 제목은 B, 기록은 옮겨져 있다


def test_inbox_flow(tmp_path, capsys):
    root, run = setup(tmp_path, [raw_session(id="session_A"), raw_session(id="session_B", title="모호한 세션")])
    run("new-work", "--title", "A", "--project", "ALPHA")
    run("new-work", "--title", "B", "--project", "ALPHA")
    assert run("inbox-classify", "session_B", "--guess", "w0001", "--reason", "제목이 모호", "--summary", "뭔가 함") == 0
    assert run("inbox-relation", "w0001", "w0002", "--type", "선행", "--evidence", "근거 한 줄") == 0
    capsys.readouterr()
    assert run("inbox") == 0
    out = capsys.readouterr().out
    assert "i0001" in out and "모호한 세션" in out and "제목이 모호" in out and "A (w0001)" in out
    assert "i0002" in out and "근거 한 줄" in out
    assert run("resolve", "i0001", "--accept") == 1                     # 카드를 안 알려 줌
    assert run("resolve", "i0001", "--accept", "--work", "w0002") == 0
    assert run("resolve", "i0002", "--reject") == 0
    capsys.readouterr()
    run("inbox")
    assert "없습니다" in capsys.readouterr().out
    assert run("history", "w0002") == 0 and "뭔가 함" in capsys.readouterr().out


def test_resolve_several_at_once_is_all_or_nothing(tmp_path, capsys):
    root, run = setup(tmp_path, [raw_session(id="session_A")])
    run("new-work", "--title", "A", "--project", "ALPHA")
    run("new-work", "--title", "B", "--project", "ALPHA")
    run("inbox-relation", "w0001", "w0002", "--type", "참조", "--evidence", "x")
    before = snapshot(root)
    assert run("resolve", "i0001", "i0099", "--accept") == 1
    assert snapshot(root) == before


def test_promote_and_oneoff(tmp_path, capsys):
    root, run = setup(tmp_path, [raw_session(id="session_A"), raw_session(id="session_B")])
    assert run("oneoff", "session_A", "--project", "ALPHA", "--summary", "조회") == 0
    assert run("oneoff", "session_B", "--project", "ALPHA", "--summary", "표 작성") == 0
    assert run("promote", "--title", "요금 분석", "--project", "ALPHA", "session_A", "session_B") == 0
    assert json.loads((root / "data" / "oneoffs.json").read_text(encoding="utf-8")) == []


def test_defer_marks_old_sessions_collected(tmp_path, capsys):
    root, run = setup(tmp_path, [
        raw_session(id="session_OLD", created_at="2026-11-20T01:00:00Z", updated_at="2026-11-20T03:00:00Z"),
        raw_session(id="session_NEW", created_at="2026-11-30T01:00:00Z", updated_at="2026-11-30T03:00:00Z")])
    assert run("defer", "--before", "2026-11-29") == 0
    capsys.readouterr()
    run("pending")
    out = capsys.readouterr().out
    assert "session_NEW" in out and "session_OLD" not in out


def test_ingest_unreadable_page_returns_2(tmp_path, capsys):
    root = tmp_path / "repo"
    seed_projects(root)
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A")]], saved_to=tmp_path / "big.txt")
    (tmp_path / "big.txt").unlink()
    assert main(["ingest", "--transcript", str(t)], root=root) == 2
    assert "읽지 못한 페이지 1" in capsys.readouterr().out


def test_ingest_reports_counts(tmp_path, capsys):
    root = tmp_path / "repo"
    seed_projects(root)
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A")], [raw_session(id="session_B")]])
    assert main(["ingest", "--transcript", str(t)], root=root) == 0
    assert "새 세션 2 · 바뀐 세션 0 · 읽지 못한 페이지 0" in capsys.readouterr().out


def test_scan_plan_and_board_and_status(tmp_path, capsys):
    root, run = setup(tmp_path, [raw_session(id="session_A", status_bucket="SESSION_STATUS_BUCKET_BLOCKED",
                                             post_turn_summary={"needs_action": "형식 답변"})])
    capsys.readouterr()
    assert run("scan-plan") == 0 and "full" in capsys.readouterr().out
    assert run("board") == 0 and "형식 답변" in capsys.readouterr().out
    assert run("status") == 0
    assert "아직 수집한 적 없음" in (root / "STATUS.md").read_text(encoding="utf-8")


def test_add_project(tmp_path, capsys):
    root = tmp_path / "repo"
    seed_projects(root)
    assert main(["add-project", "--key", "감마", "--name", "감마 사업", "--alias", "G", "--vault-path", "01_Projects/감마"],
                root=root) == 0
    assert main(["add-project", "--key", "alpha", "--name", "겹침"], root=root) == 1
    assert main(["new-work", "--title", "x", "--project", "g"], root=root) == 0


def test_guard_command(tmp_path, capsys, monkeypatch):
    import chase.cli as cli
    root = tmp_path / "repo"
    seed_projects(root)
    monkeypatch.setattr(cli, "_origin_url", lambda root: "https://github.com/o/r")
    monkeypatch.setattr(cli.guard, "is_private", lambda url: False)
    assert main(["guard"], root=root) == 1 and "공개" in capsys.readouterr().err
    monkeypatch.setattr(cli.guard, "is_private", lambda url: True)
    assert main(["guard"], root=root) == 0


def test_ingest_without_any_list_result_returns_2(tmp_path, capsys):
    root = tmp_path / "repo"
    seed_projects(root)
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A")]], tool="mcp__other__something")
    assert main(["ingest", "--transcript", str(t)], root=root) == 2
    assert "찾지 못했습니다" in capsys.readouterr().out


# ---- 최종 검토에서 나온 것 ----
def test_sessions_find_lists_ids(tmp_path, capsys):
    root, run = setup(tmp_path, [raw_session(id="session_A", title="제안서 초안"), raw_session(id="session_B", title="단가 조회")])
    run("oneoff", "session_B", "--project", "ALPHA", "--summary", "조회")
    capsys.readouterr()
    assert run("sessions", "--find", "단가") == 0
    out = capsys.readouterr().out
    assert "session_B" in out and "단발 작업" in out and "session_A" not in out


def test_undo_commands(tmp_path, capsys):
    root, run = setup(tmp_path, [raw_session(id="session_A")])
    run("new-work", "--title", "A", "--project", "ALPHA", "--session", "session_A", "--summary", "x")
    run("new-work", "--title", "B", "--project", "ALPHA")
    run("manual", "w0001", "--summary", "잘못 넣은 기록")
    run("relate", "w0001", "w0002", "--type", "참조")
    assert run("remove-record", "w0001", "--date", TODAY) == 0
    assert run("unrelate", "w0001", "w0002") == 0
    assert run("detach", "session_A", "--oneoff", "베타") == 0
    assert run("edit-project", "베타", "--add-alias", "B2") == 0
    assert run("vault-ignore-author", "시험 봇") == 0
    w = json.loads((root / "data" / "works" / "w0001.json").read_text(encoding="utf-8"))
    assert w["log"] == [] and w["related"] == []
    assert json.loads((root / "data" / "meta.json").read_text(encoding="utf-8"))["vault_exclude_authors"] == ["시험 봇"]
    assert json.loads((root / "data" / "oneoffs.json").read_text(encoding="utf-8"))[0]["project"] == "베타"


def test_stale_run_file_is_restarted(tmp_path, capsys):
    root, run = setup(tmp_path, [raw_session(id="session_A")])
    cur = root / "data" / "runs" / "_current.json"
    cur.write_text(json.dumps({"started": "2026-01-01T00:00:00Z", "entries": ["zzz"], "problems": ["옛 문제"]}),
                   encoding="utf-8")
    t = write_transcript(tmp_path / "t2.jsonl", [[raw_session(id="session_A")]])
    assert run("ingest", "--transcript", str(t)) == 0
    now = json.loads(cur.read_text(encoding="utf-8"))
    assert now["problems"] == [] and now["entries"] == [] and now["started"] > "2026-12-01"
