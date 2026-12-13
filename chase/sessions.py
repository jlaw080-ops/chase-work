"""세션 색인: 목록에서 온 세션을 장부에 반영하고, 처리 대기·세션 현황을 계산한다."""
from __future__ import annotations

from datetime import datetime, timezone

from .timeutil import days_between, kst_date, parse_iso

LISTED_FIELDS = ("title", "origin", "environment_kind", "device", "machine_id", "tags",
                 "created_at", "updated_at", "bucket", "archived", "recent_action", "needs_action")
BOARD_GROUPS = (("답 기다림", "BLOCKED"), ("작업 중", "WORKING"), ("검토 준비", "REVIEW_READY"), ("오류", "FAILED"))
RECENT_DONE_DAYS = 3
FULL_SCAN_EVERY_DAYS = 7
RECENT_SCAN_DAYS = 60


def _ts(iso: str) -> datetime:
    try:
        return parse_iso(iso)
    except (ValueError, TypeError, AttributeError):
        return datetime.min.replace(tzinfo=timezone.utc)


def upsert(store, records: list[dict], now_iso: str, last_run_at: str | None = None) -> dict:
    """last_run_at은 직전에 끝난 수집의 시각이다. 다 기록해 둔 세션이 다시 움직인 것을 처음 볼 때,
    "그 수집 때까지는 조용했다"는 사실을 quiet_until에 적어 둔다(기록의 기간 계산에 쓴다)."""
    new = changed = 0
    for rec in records:
        cur = store.sessions.get(rec["id"])
        if cur is None:
            store.sessions[rec["id"]] = {**{k: rec[k] for k in ("id", *LISTED_FIELDS)},
                                         "placement": None, "work_id": None, "confirmed": False,
                                         "collected_updated_at": None, "first_seen": now_iso}
            new += 1
            continue
        if _ts(rec["updated_at"]) < _ts(cur["updated_at"]):
            continue  # 더 오래된 페이지가 뒤늦게 온 경우
        if any(cur.get(k) != rec[k] for k in LISTED_FIELDS):
            caught_up = cur.get("collected_updated_at") == cur.get("updated_at")
            if caught_up and last_run_at and rec["updated_at"] != cur.get("updated_at"):
                cur["quiet_until"] = last_run_at
            cur.update({k: rec[k] for k in LISTED_FIELDS})
            changed += 1
    return {"new": new, "changed": changed}


def pending(store) -> list[dict]:
    """마지막으로 기록한 뒤에 움직인 세션. 오래된 것부터."""
    out = [s for s in store.sessions.values()
           if s.get("placement") != "ignored" and s.get("updated_at") != s.get("collected_updated_at")]
    return sorted(out, key=lambda s: (_ts(s["updated_at"]), s["id"]))


def mark_collected(store, session_id: str) -> None:
    s = store.session(session_id)
    s["collected_updated_at"] = s["updated_at"]
    s.pop("quiet_until", None)


def board(store, today: str) -> dict[str, list[dict]]:
    live = [s for s in store.sessions.values() if not s.get("archived")]
    live.sort(key=lambda s: (_ts(s["updated_at"]), s["id"]), reverse=True)
    out = {label: [s for s in live if s.get("bucket") == bucket] for label, bucket in BOARD_GROUPS}
    out["최근 끝남"] = [s for s in live if s.get("bucket") == "COMPLETED" and s.get("updated_at")
                     and 0 <= days_between(kst_date(s["updated_at"]), today) <= RECENT_DONE_DAYS]
    return out


def is_oneoff_shape(rec: dict) -> bool:
    """하루 안에 시작해서 끝난, 갈래(fork)가 아닌 세션."""
    if not rec.get("created_at") or not rec.get("updated_at"):
        return False
    return (kst_date(rec["created_at"]) == kst_date(rec["updated_at"])
            and rec.get("bucket") == "COMPLETED" and "(fork" not in rec.get("title", ""))


def scan_plan(store, today: str) -> dict:
    last = store.meta.get("last_full_scan")
    if not last or days_between(last, today) >= FULL_SCAN_EVERY_DAYS:
        return {"mode": "full"}
    return {"mode": "recent", "recent_days": RECENT_SCAN_DAYS}
