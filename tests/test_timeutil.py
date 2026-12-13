from datetime import datetime, timezone

from chase.timeutil import days_between, kst_date, kst_stamp, today_kst


def test_kst_date_crosses_midnight():
    assert kst_date("2026-11-25T15:30:00Z") == "2026-11-26"
    assert kst_date("2026-11-25T14:59:59.123456Z") == "2026-11-25"


def test_kst_stamp():
    assert kst_stamp("2026-11-26T00:08:19.151699Z") == "2026-11-26 09:08"


def test_days_between():
    assert days_between("2026-11-01", "2026-11-15") == 14


def test_today_kst_uses_korean_date():
    assert today_kst(datetime(2026, 11, 25, 16, 0, tzinfo=timezone.utc)) == "2026-11-26"
