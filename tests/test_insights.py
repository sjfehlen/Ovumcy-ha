"""Pure cycle math."""
from datetime import date

from custom_components.hearthcycle.insights import cycles, period_days, predicted_period, summary

from .conftest import DAYS


def test_period_days_keeps_only_period_fields():
    logged = period_days(DAYS)
    assert set(logged) == {"2026-11-15", "2026-11-16", "2026-11-17", "2026-12-13", "2026-12-14"}
    assert logged["2026-11-16"] == {"period": True, "flow": "heavy", "start": False, "uncertain": False}
    assert all("notes" not in v for v in logged.values())


def test_cycles_from_marks():
    result = cycles(period_days(DAYS), date(2026, 12, 14))
    assert result[0] == {"start": "2026-12-13", "length": None, "period_length": 2, "current": True}
    assert result[1] == {"start": "2026-11-15", "length": 28, "period_length": 3, "current": False}


def test_cycles_fallback_without_marks():
    days = [
        {"date": "2026-10-01", "is_period": True},
        {"date": "2026-10-02", "is_period": True},
        {"date": "2026-10-30", "is_period": True},
    ]
    result = cycles(period_days(days), date(2026, 11, 5))
    assert [c["start"] for c in result] == ["2026-10-30", "2026-10-01"]
    assert result[1]["length"] == 29


def test_summary():
    cyc = [
        {"length": None, "period_length": 2},
        {"length": 28, "period_length": 3},
        {"length": 31, "period_length": 5},
    ]
    s = summary(cyc)
    assert s["completed"] == 2
    assert s["average_length"] == 29.5
    assert s["variation"] == 3
    assert s["average_period"] == 3.3


def test_summary_empty():
    assert summary([])["average_length"] is None


def test_predicted_period():
    days = predicted_period({"next_period_start": "2027-01-11", "average_period_length": 4.6})
    assert days == ["2027-01-11", "2027-01-12", "2027-01-13", "2027-01-14", "2027-01-15"]
    assert predicted_period({"next_period_start": None}) == []
