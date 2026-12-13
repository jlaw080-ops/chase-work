import os
import subprocess

import pytest

from chase.ledger import create_work, log_manual, log_oneoff, log_session
from chase.store import ChaseError
from chase.vaultcheck import unlogged_changes, vault_changes


def _commit(repo, path, when, author="시험 사용자"):
    f = repo / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(when, encoding="utf-8")
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when,
           "GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": author, "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "c"], check=True, env=env)


@pytest.fixture
def vault_repo(tmp_path):
    repo = tmp_path / "vault"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    _commit(repo, "01_Projects/알파/제안서.md", "2026-11-24T12:00:00+09:00")
    _commit(repo, "05_Daily/2026-11-24.md", "2026-11-24T18:55:00+09:00", author="시험 봇")
    return repo


def test_vault_changes_excludes_bot(vault_repo):
    assert vault_changes(vault_repo, "2026-11-01", exclude_authors=["시험 봇"]) == [
        ("2026-11-24", "01_Projects/알파/제안서.md")]
    assert len(vault_changes(vault_repo, "2026-11-01")) == 2


def test_vault_changes_uses_korean_date(vault_repo):
    _commit(vault_repo, "01_Projects/알파/밤작업.md", "2026-11-25T23:30:00+00:00")
    assert ("2026-11-26", "01_Projects/알파/밤작업.md") in vault_changes(vault_repo, "2026-11-01")


def test_vault_changes_respects_since(vault_repo):
    assert vault_changes(vault_repo, "2026-12-01") == []


def test_vault_changes_missing_repo(tmp_path):
    with pytest.raises(ChaseError):
        vault_changes(tmp_path / "없는폴더", "2026-11-01")


def test_unlogged_changes(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    log_session(seeded, "session_A", "x", work_id=w)   # 11/24 기록
    changes = [("2026-11-24", "01_Projects/알파/a.md"), ("2026-11-25", "01_Projects/알파/b.md"),
               ("2026-11-28", "01_Projects/알파/c.md"), ("2026-11-28", "05_Daily/2026-11-28.md"),
               ("2026-11-28", "01_Projects/알파별관/d.md")]
    assert unlogged_changes(seeded, changes) == [
        {"project": "ALPHA", "date": "2026-11-28", "paths": ["01_Projects/알파/c.md"]}]


def test_unlogged_changes_counts_oneoff_and_manual_records(seeded):
    w = create_work(seeded, "제안서", "베타")
    log_manual(seeded, w, "2026-11-28", "전화 회의")
    log_oneoff(seeded, "session_A", "ALPHA", "조회")     # 11/24
    changes = [("2026-11-24", "01_Projects/알파/a.md"), ("2026-11-28", "01_Projects/베타/b.md")]
    assert unlogged_changes(seeded, changes) == []


def test_unlogged_changes_sorted_and_capped(seeded):
    changes = [("2026-11-28", f"01_Projects/베타/{n}.md") for n in range(7)]
    changes += [("2026-11-27", "01_Projects/알파/a.md"), ("2026-11-28", "01_Projects/알파/a.md"),
                ("2026-11-28", "01_Projects/알파/a.md")]
    out = unlogged_changes(seeded, changes)
    assert [(c["date"], c["project"]) for c in out] == [("2026-11-27", "ALPHA"), ("2026-11-28", "ALPHA"),
                                                        ("2026-11-28", "베타")]
    assert len(out[2]["paths"]) == 5 and out[2]["more"] == 2 and out[1]["paths"] == ["01_Projects/알파/a.md"]


def test_unlogged_changes_treats_span_days_as_logged(seeded):
    w = create_work(seeded, "제안서", "ALPHA")
    log_session(seeded, "session_A", "x", work_id=w)                     # 11/24
    seeded.works[w]["log"][0]["since"] = "2026-11-18"
    changes = [("2026-11-20", "01_Projects/알파/a.md"), ("2026-11-15", "01_Projects/알파/b.md")]
    assert [c["date"] for c in unlogged_changes(seeded, changes)] == ["2026-11-15"]
