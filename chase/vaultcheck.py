"""볼트(Obsidian 저장소)의 변경 이력과 장부를 맞대어 '세션 기록 없는 변경'을 찾는다.

볼트는 읽기만 한다(git log만 부른다).
"""
from __future__ import annotations

import subprocess
from datetime import date, timedelta
from pathlib import Path

from .store import ChaseError
from .timeutil import kst_date

MAX_PATHS = 5


def vault_changes(vault: Path, since: str, exclude_authors=()) -> list[tuple[str, str]]:
    """(한국 날짜, 경로) 목록. exclude_authors에 있는 작성자(자동 기록 봇 등)의 커밋은 뺀다."""
    cmd = ["git", "-c", "core.quotepath=false", "-C", str(vault), "log", f"--since={since}",
           "--name-only", "--format=@@%aI|%an"]
    try:
        run = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        raise ChaseError(f"git을 실행하지 못했습니다: {e}") from None
    if run.returncode != 0:
        raise ChaseError(f"볼트 변경 이력을 읽지 못했습니다 ({vault}): {run.stderr.strip()[:200]}")
    skip = set(exclude_authors)
    out: list[tuple[str, str]] = []
    day = None
    for line in run.stdout.splitlines():
        if line.startswith("@@"):
            stamp, _, author = line[2:].partition("|")
            day = None if author in skip else kst_date(stamp)
        elif line.strip() and day:
            out.append((day, line.strip()))
    return sorted(set(out))


def _project_for(store, path: str) -> str | None:
    best = None
    for p in store.projects:
        for root in p.get("vault_paths", []):
            root = root.rstrip("/")
            if root and (path == root or path.startswith(root + "/")) and (best is None or len(root) > best[0]):
                best = (len(root), p["key"])
    return best[1] if best else None


def unlogged_changes(store, changes) -> list[dict]:
    """프로젝트 폴더가 바뀐 날인데, 그 날짜나 하루 전에 그 프로젝트의 작업 기록이 없는 경우."""
    logged: dict[str, set[str]] = {}
    for w in store.works.values():
        days = logged.setdefault(w["project"], set())
        for e in w["log"]:      # 여러 날에 걸친 기록은 그 사이의 날도 기록이 있는 것으로 본다
            d = date.fromisoformat(e.get("since") or e["date"])
            while d.isoformat() <= e["date"]:
                days.add(d.isoformat())
                d += timedelta(days=1)
    for o in store.oneoffs:
        logged.setdefault(o["project"], set()).add(o["date"])
    found: dict[tuple[str, str], list[str]] = {}
    for day, path in sorted(set(changes)):
        key = _project_for(store, path)
        if key is None:
            continue
        before = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        if day in logged.get(key, ()) or before in logged.get(key, ()):
            continue
        found.setdefault((day, key), []).append(path)
    out = []
    for (day, key), paths in sorted(found.items()):
        row = {"project": key, "date": day, "paths": paths[:MAX_PATHS]}
        if len(paths) > MAX_PATHS:
            row["more"] = len(paths) - MAX_PATHS
        out.append(row)
    return out
