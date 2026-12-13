import json
import subprocess
import sys

from chase.cli import main
from tests.conftest import raw_session, seed_projects, snapshot, write_transcript


def test_collect_twice_is_idempotent(tmp_path, capsys):
    root = tmp_path / "repo"
    seed_projects(root)
    t = write_transcript(tmp_path / "t.jsonl", [[
        raw_session(id="session_A", title="26.11.24-제안서 작성", tags=["알파"]),
        raw_session(id="session_B", title="요금 통계 조회", tags=["알파"]),
        raw_session(id="session_C", title="모호한 세션")]])

    def run(*a):
        return main(["--today", "2026-11-26", *a], root=root)
    assert run("ingest", "--transcript", str(t)) == 0
    assert run("new-work", "--title", "제안서 작성", "--project", "ALPHA", "--session", "session_A",
               "--summary", "초안") == 0
    assert run("oneoff", "session_B", "--project", "ALPHA", "--summary", "요금 조회") == 0
    assert run("inbox-classify", "session_C", "--guess", "", "--reason", "제목이 모호", "--summary", "?") == 0
    assert run("finish-run", "--scan", "full") == 0
    first = snapshot(root)
    run_record = json.loads((root / "data" / "runs" / "2026-11-26.json").read_text(encoding="utf-8"))
    assert (run_record["new_logs"], run_record["inbox_open"], run_record["unread"]) == (2, 1, 0)
    assert json.loads(first["meta.json"])["last_full_scan"] == "2026-11-26"
    assert run("ingest", "--transcript", str(t)) == 0
    assert run("finish-run", "--scan", "recent") == 0
    assert snapshot(root) == first
    second = json.loads((root / "data" / "runs" / "2026-11-26.json").read_text(encoding="utf-8"))
    assert second["new_logs"] == 0
    status = (root / "STATUS.md").read_text(encoding="utf-8")
    assert "제안서 작성" in status and "새 기록 0 · 확인 대기 1" in status
    assert not (root / "data" / "runs" / "_current.json").exists()


def test_next_day_activity_adds_one_line(tmp_path, capsys):
    root = tmp_path / "repo"
    seed_projects(root)
    day1 = write_transcript(tmp_path / "1.jsonl", [[raw_session(id="session_A")]])
    day2 = write_transcript(tmp_path / "2.jsonl", [[raw_session(id="session_A", updated_at="2026-11-25T02:00:00Z")]])
    main(["--today", "2026-11-25", "ingest", "--transcript", str(day1)], root=root)
    main(["--today", "2026-11-25", "new-work", "--title", "제안서 작성", "--project", "ALPHA",
          "--session", "session_A", "--summary", "1일차"], root=root)
    assert main(["--today", "2026-11-25", "finish-run"], root=root) == 0
    main(["--today", "2026-11-26", "ingest", "--transcript", str(day2)], root=root)
    capsys.readouterr()
    main(["--today", "2026-11-26", "pending"], root=root)
    assert "제안서 작성 (w0001)" in capsys.readouterr().out          # 어느 카드로 갈지 알려 준다
    assert main(["--today", "2026-11-26", "log", "session_A", "--summary", "2일차"], root=root) == 0
    assert main(["--today", "2026-11-26", "finish-run"], root=root) == 0
    log = json.loads((root / "data" / "works" / "w0001.json").read_text(encoding="utf-8"))["log"]
    assert [(e["date"], e["summary"]) for e in log] == [("2026-11-24", "1일차"), ("2026-11-25", "2일차")]
    assert json.loads((root / "data" / "runs" / "2026-11-26.json").read_text(encoding="utf-8"))["new_logs"] == 1


def test_finish_run_flags_unhandled(tmp_path, capsys):
    root = tmp_path / "repo"
    seed_projects(root)
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A")]])
    main(["ingest", "--transcript", str(t)], root=root)
    assert main(["finish-run"], root=root) == 2
    assert "session_A" in capsys.readouterr().out
    assert "읽지 못한 세션 1" in (root / "STATUS.md").read_text(encoding="utf-8")


def test_finish_run_proposes_done_and_vault_gaps(tmp_path, capsys):
    root = tmp_path / "repo"
    seed_projects(root)
    vault = tmp_path / "vault"
    vault.mkdir()
    env_git = ["git", "-C", str(vault), "-c", "user.name=시험 사용자", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "-C", str(vault), "init", "-q"], check=True)
    (vault / "01_Projects" / "알파").mkdir(parents=True)
    (vault / "01_Projects" / "알파" / "a.md").write_text("x", encoding="utf-8")
    subprocess.run([*env_git, "add", "-A"], check=True)
    subprocess.run([*env_git, "commit", "-q", "-m", "c", "--date", "2026-12-10T12:00:00+09:00"], check=True,
                   env={**__import__("os").environ, "GIT_COMMITTER_DATE": "2026-12-10T12:00:00+09:00"})
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A")]])

    def run(*a):
        return main(["--today", "2026-12-13", *a], root=root)
    run("ingest", "--transcript", str(t))
    run("new-work", "--title", "제안서 작성", "--project", "ALPHA", "--session", "session_A", "--summary", "초안")
    assert run("vault-check", "--vault", str(vault)) == 0
    assert run("finish-run") == 0
    rec = json.loads((root / "data" / "runs" / "2026-12-13.json").read_text(encoding="utf-8"))
    assert rec["vault_checked"] is True
    assert rec["unlogged"] == [{"project": "ALPHA", "date": "2026-12-10", "paths": ["01_Projects/알파/a.md"]}]
    status = (root / "STATUS.md").read_text(encoding="utf-8")
    assert "완료로 보임 1건" in status and "세션 기록 없는 변경 1" in status and "볼트 대조 생략" not in status
    assert not (root / "data" / "runs" / "_vault.json").exists()


def test_module_entry_point(tmp_path):
    root = tmp_path / "repo"
    seed_projects(root)
    import chase
    repo = __import__("pathlib").Path(chase.__file__).resolve().parent.parent
    r = subprocess.run([sys.executable, "-m", "chase", "works"], cwd=root, capture_output=True, text=True,
                       env={**__import__("os").environ, "PYTHONPATH": str(repo)})
    assert r.returncode == 0 and "없습니다" in r.stdout


def test_finish_twice_keeps_the_run_record(tmp_path, capsys):
    """마무리 → 남은 세션 처리 → 다시 마무리. 두 번째 마무리가 앞의 숫자와 볼트 대조를 잃으면 안 된다."""
    root = tmp_path / "repo"
    seed_projects(root)
    vault = tmp_path / "vault"
    vault.mkdir()
    subprocess.run(["git", "-C", str(vault), "init", "-q"], check=True)
    (vault / "README.md").write_text("x", encoding="utf-8")
    subprocess.run(["git", "-C", str(vault), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(vault), "-c", "user.name=시험", "-c", "user.email=t@example.invalid",
                    "commit", "-q", "-m", "c"], check=True)
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A"), raw_session(id="session_B")]])

    def run(*a):
        return main(["--today", "2026-11-26", *a], root=root)
    run("ingest", "--transcript", str(t))
    run("new-work", "--title", "제안서 작성", "--project", "ALPHA", "--session", "session_A", "--summary", "초안")
    run("vault-check", "--vault", str(vault))
    assert run("finish-run") == 2
    assert run("oneoff", "session_B", "--project", "ALPHA", "--summary", "조회") == 0
    assert run("finish-run") == 0
    rec = json.loads((root / "data" / "runs" / "2026-11-26.json").read_text(encoding="utf-8"))
    assert (rec["new_logs"], rec["unread"], rec["vault_checked"]) == (2, 0, True)
    assert not (root / "data" / "runs" / "_current.json").exists()


def test_unread_page_is_loud_and_blocks_full_scan_mark(tmp_path, capsys):
    root = tmp_path / "repo"
    seed_projects(root)
    t = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A")], [raw_session(id="session_B")]], broken=[1])

    def run(*a):
        return main(["--today", "2026-11-26", *a], root=root)
    assert run("ingest", "--transcript", str(t)) == 2
    run("oneoff", "session_A", "--project", "ALPHA", "--summary", "조회")
    capsys.readouterr()
    assert run("finish-run", "--scan", "full") == 2
    assert "읽지 못한 페이지 1" in capsys.readouterr().out
    assert "읽지 못한 페이지 1" in (root / "STATUS.md").read_text(encoding="utf-8")
    assert json.loads((root / "data" / "meta.json").read_text(encoding="utf-8"))["last_full_scan"] is None
    t2 = write_transcript(tmp_path / "t.jsonl", [[raw_session(id="session_A")], [raw_session(id="session_B")],
                                                  [raw_session(id="session_B")]],
                          inputs=[{"limit": 100}, {"limit": 100, "after_id": "p1"}, {"limit": 100, "after_id": "p1"}],
                          broken=[1])
    assert run("ingest", "--transcript", str(t2)) == 0            # 다시 불러 성공하면 문제가 풀린다
    run("oneoff", "session_B", "--project", "ALPHA", "--summary", "조회")
    assert run("finish-run", "--scan", "full") == 0
    assert json.loads((root / "data" / "meta.json").read_text(encoding="utf-8"))["last_full_scan"] == "2026-11-26"


def test_idle_session_that_resumes_shows_a_gap_not_a_span(tmp_path, capsys):
    root = tmp_path / "repo"
    seed_projects(root)
    day1 = write_transcript(tmp_path / "1.jsonl", [[raw_session(id="session_A")]])                      # 11/24
    day2 = write_transcript(tmp_path / "2.jsonl", [[raw_session(id="session_A", updated_at="2026-12-10T02:00:00Z")]])
    main(["--today", "2026-11-25", "ingest", "--transcript", str(day1)], root=root)
    main(["--today", "2026-11-25", "new-work", "--title", "제안서 작성", "--project", "ALPHA",
          "--session", "session_A", "--summary", "1일차"], root=root)
    assert main(["--today", "2026-11-25", "finish-run"], root=root) == 0
    main(["--today", "2026-12-11", "ingest", "--transcript", str(day2)], root=root)
    main(["--today", "2026-12-11", "log", "session_A", "--summary", "다시 시작"], root=root)
    capsys.readouterr()
    main(["--today", "2026-12-11", "history", "w0001"], root=root)
    out = capsys.readouterr().out
    assert "16일 공백" in out and "- 2026-12-10 「시험 세션」 다시 시작" in out
