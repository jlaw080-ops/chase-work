"""장부 파일 읽기·쓰기."""
from __future__ import annotations

import json
import os
from pathlib import Path

STATUSES = ("할 일", "진행 중", "보류", "완료")


class ChaseError(Exception):
    """사용자에게 그대로 보여 줄 수 있는 한국어 오류."""


def _read(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.projects: list = []
        self.sessions: dict = {}
        self.works: dict = {}
        self.oneoffs: list = []
        self.inbox: list = []
        self.meta: dict = {"counters": {"w": 0, "i": 0}, "last_full_scan": None}

    @property
    def data(self) -> Path:
        return self.root / "data"

    @classmethod
    def load(cls, root: Path) -> "Store":
        s = cls(root)
        d = s.data
        s.projects = _read(d / "projects.json", [])
        s.sessions = _read(d / "sessions.json", {})
        s.oneoffs = _read(d / "oneoffs.json", [])
        s.inbox = _read(d / "inbox.json", [])
        s.meta = _read(d / "meta.json", s.meta)
        works_dir = d / "works"
        if works_dir.is_dir():
            for f in sorted(works_dir.glob("*.json")):
                w = json.loads(f.read_text(encoding="utf-8"))
                s.works[w["id"]] = w
        return s

    def save(self) -> None:
        d = self.data
        _write(d / "projects.json", self.projects)
        _write(d / "sessions.json", self.sessions)
        _write(d / "oneoffs.json", self.oneoffs)
        _write(d / "inbox.json", self.inbox)
        _write(d / "meta.json", self.meta)
        works_dir = d / "works"
        works_dir.mkdir(parents=True, exist_ok=True)
        for wid, w in self.works.items():
            _write(works_dir / f"{wid}.json", w)
        for f in works_dir.glob("*.json"):
            if f.stem not in self.works:
                f.unlink()

    # ---- 찾기 ----
    def project(self, name: str) -> dict:
        want = (name or "").strip().casefold()
        for p in self.projects:
            names = [p["key"], p.get("name", ""), *p.get("aliases", [])]
            if want and want in (n.casefold() for n in names):
                return p
        valid = ", ".join(p["key"] for p in self.projects) or "(등록된 프로젝트 없음)"
        raise ChaseError(f"'{name}' 프로젝트를 찾을 수 없습니다. 쓸 수 있는 이름: {valid}")

    def work(self, work_id: str) -> dict:
        if work_id not in self.works:
            raise ChaseError(f"'{work_id}' 업무 카드를 찾을 수 없습니다. `works` 명령으로 id를 확인하세요.")
        return self.works[work_id]

    def session(self, session_id: str) -> dict:
        if session_id not in self.sessions:
            raise ChaseError(f"'{session_id}' 세션이 색인에 없습니다. 먼저 `ingest`를 실행하세요.")
        return self.sessions[session_id]

    def next_id(self, prefix: str) -> str:
        counters = self.meta.setdefault("counters", {})
        counters[prefix] = counters.get(prefix, 0) + 1
        return f"{prefix}{counters[prefix]:04d}"
