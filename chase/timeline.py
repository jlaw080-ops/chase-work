"""업무 카드의 작업 기록에서 시작·마지막 작업일, 공백, 멈춤을 계산한다."""
from __future__ import annotations

from .timeutil import days_between

GAP_DAYS = 7
STALL_DAYS = 14


def _days(work: dict) -> list[str]:
    return sorted({e["date"] for e in work.get("log", [])})


def _spans(work: dict) -> list[tuple[str, str]]:
    """기록마다 (첫날, 끝날). 여러 날에 걸친 기록은 since가 첫날이다. 겹치는 것은 이어 붙인다."""
    merged: list[list[str]] = []
    for first, last in sorted((e.get("since") or e["date"], e["date"]) for e in work.get("log", [])):
        if merged and first <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], last)
        else:
            merged.append([first, last])
    return [(a, b) for a, b in merged]


def started(work: dict) -> str | None:
    spans = _spans(work)
    return spans[0][0] if spans else None


def last_activity(work: dict) -> str | None:
    days = _days(work)
    return days[-1] if days else None


def gaps(work: dict) -> list[dict]:
    """이어지는 두 작업일 사이가 7일 이상 벌어진 구간."""
    spans = _spans(work)
    out = []
    for (_, a), (b, _) in zip(spans, spans[1:]):
        n = days_between(a, b)
        if n >= GAP_DAYS:
            out.append({"from": a, "to": b, "days": n})
    return out


def idle_days(work: dict, today: str) -> int:
    return days_between(last_activity(work) or work["created"], today)


def is_stalled(work: dict, today: str) -> bool:
    return work["status"] == "진행 중" and idle_days(work, today) >= STALL_DAYS


def done_candidates(store, today: str) -> list[str]:
    """멈춘 업무 중 끝난 것처럼 보이는 것: 마지막 기록의 세션이 끝난 상태이거나 세션 없는 기록."""
    out = []
    for wid in sorted(store.works):
        w = store.works[wid]
        if not w["log"] or not is_stalled(w, today):
            continue
        last_day = last_activity(w)
        last = [e for e in w["log"] if e["date"] == last_day]
        sids = [e["session_id"] for e in last if e.get("session_id")]
        if all(store.sessions.get(sid, {}).get("bucket") == "COMPLETED" for sid in sids):
            out.append(wid)
    return out
