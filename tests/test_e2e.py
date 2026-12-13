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
