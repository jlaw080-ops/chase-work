"""시각 계산. 장부의 모든 날짜는 한국 시간(UTC+9) 기준이다."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))


def parse_iso(iso: str) -> datetime:
    """'2026-11-25T15:30:00.123456Z' 같은 UTC 시각을 읽는다."""
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def kst_date(iso: str) -> str:
    return parse_iso(iso).astimezone(KST).strftime("%Y-%m-%d")


def kst_stamp(iso: str) -> str:
    return parse_iso(iso).astimezone(KST).strftime("%Y-%m-%d %H:%M")


def days_between(a: str, b: str) -> int:
    """b - a (일). 둘 다 'YYYY-MM-DD'."""
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def today_kst(now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    return now.astimezone(KST).strftime("%Y-%m-%d")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
