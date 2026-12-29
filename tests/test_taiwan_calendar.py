from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import exchange_calendars as xcals  # type: ignore[import-untyped]
import pytest
import yaml

from investment_strategy.domain import ApplicationFailure
from investment_strategy.infrastructure.taiwan_calendar import (
    PRODUCTION_OVERRIDES,
    TaiwanTradingCalendar,
)


class FakeEngine:
    first_session = date(2026, 1, 2)
    last_session = date(2026, 12, 31)

    def __init__(self, sessions: set[date]) -> None:
        self.sessions = sessions

    def is_session(self, day: date) -> bool:
        return day in self.sessions

    def sessions_in_range(self, start: date, end: date) -> tuple[date, ...]:
        return tuple(sorted(day for day in self.sessions if start <= day <= end))


SESSIONS = {
    date(2026, 1, 2),
    date(2026, 1, 5),
    date(2026, 1, 6),
    date(2026, 1, 7),
    date(2026, 1, 8),
    date(2026, 1, 9),
}


def test_market_date_uses_asia_taipei() -> None:
    calendar = TaiwanTradingCalendar(engine=FakeEngine(SESSIONS))
    assert calendar.market_date(datetime(2026, 1, 4, 16, 30, tzinfo=UTC)) == date(2026, 1, 5)


def test_engine_sessions_and_non_sessions_are_preserved_without_duplicate_calendar() -> None:
    calendar = TaiwanTradingCalendar(engine=FakeEngine(SESSIONS))
    assert calendar.is_trading_day(date(2026, 1, 5))
    assert not calendar.is_trading_day(date(2026, 1, 4))


def test_completion_boundary_is_conservative_1333_taipei() -> None:
    calendar = TaiwanTradingCalendar(engine=FakeEngine(SESSIONS))
    before = datetime(2026, 1, 5, 5, 32, tzinfo=UTC)
    after = datetime(2026, 1, 5, 5, 33, tzinfo=UTC)
    assert not calendar.is_session_complete(date(2026, 1, 5), before)
    assert calendar.is_session_complete(date(2026, 1, 5), after)
    assert calendar.latest_completed_trading_day(before) == date(2026, 1, 2)
    assert calendar.latest_completed_trading_day(after) == date(2026, 1, 5)


def test_historical_exceptional_closure_is_not_a_completed_session() -> None:
    calendar = TaiwanTradingCalendar()
    now = datetime(2026, 8, 11, 14, 0, tzinfo=UTC)

    assert not calendar.is_trading_day(date(2024, 7, 24))
    assert not calendar.is_session_complete(date(2024, 7, 24), now)


def test_engine_unavailable_range_maps_to_calendar_unavailable() -> None:
    calendar = TaiwanTradingCalendar(engine=FakeEngine(SESSIONS))
    with pytest.raises(ApplicationFailure) as exc:
        calendar.trading_days(date(2025, 12, 31), date(2026, 1, 5))
    assert exc.value.failure.code == "CALENDAR_UNAVAILABLE"


def test_repository_override_wins_and_engine_is_used_without_override() -> None:
    calendar = TaiwanTradingCalendar(
        engine=FakeEngine(SESSIONS),
        overrides={date(2026, 1, 5): False, date(2026, 1, 10): True},
    )
    assert not calendar.is_trading_day(date(2026, 1, 5))
    assert calendar.is_trading_day(date(2026, 1, 10))
    assert calendar.is_trading_day(date(2026, 1, 6))


def test_approved_official_regressions_record_engine_or_override_resolution() -> None:
    fixture_path = Path(__file__).parent / "fixtures" / "taiwan_calendar_regressions.yaml"
    payload = yaml.safe_load(fixture_path.read_text(encoding="utf-8"))
    engine = xcals.get_calendar("XTAI", start="2018-01-01", end="2028-01-10")
    raw_engine_calendar = TaiwanTradingCalendar(engine=engine, overrides={})
    final_calendar = TaiwanTradingCalendar(engine=engine)
    expected_overrides: dict[date, bool] = {}

    for case in payload["cases"]:
        day = date.fromisoformat(case["date"])
        expected = bool(case["expected_session"])
        raw_engine_result = raw_engine_calendar.is_trading_day(day)
        final_result = final_calendar.is_trading_day(day)

        if case["resolution"] == "engine":
            assert raw_engine_result is expected
        else:
            assert case["resolution"] == "override"
            assert raw_engine_result is not expected
            expected_overrides[day] = expected
        assert final_result is expected
        assert date.fromisoformat(case["retrieval_date"]).isoformat() == case["retrieval_date"]
        assert case["sources"]
        assert case["evidence_note"]

    assert expected_overrides == PRODUCTION_OVERRIDES


def test_constitution_day_is_not_a_completed_eod_session() -> None:
    calendar = TaiwanTradingCalendar()
    holiday = date(2026, 12, 25)
    now = datetime(2026, 12, 25, 6, 0, tzinfo=UTC)
    assert not calendar.is_trading_day(holiday)
    assert not calendar.is_session_complete(holiday, now)
    assert calendar.latest_completed_trading_day(now) == date(2026, 12, 24)
    assert calendar.trading_days(date(2026, 12, 24), date(2026, 12, 28)) == (
        date(2026, 12, 24),
        date(2026, 12, 28),
    )


def test_lunar_new_year_settlement_days_are_not_trading_days() -> None:
    engine = xcals.get_calendar("XTAI", start="2027-01-01", end="2028-01-10")
    calendar = TaiwanTradingCalendar(engine=engine)
    assert calendar.trading_days(date(2027, 2, 1), date(2027, 2, 11)) == (
        date(2027, 2, 1),
        date(2027, 2, 11),
    )
    now = datetime(2027, 2, 3, 6, 0, tzinfo=UTC)
    assert calendar.latest_completed_trading_day(now) == date(2027, 2, 1)


def test_production_override_does_not_extend_engine_coverage() -> None:
    calendar = TaiwanTradingCalendar(engine=FakeEngine(SESSIONS))
    override_day = date(2027, 2, 2)
    with pytest.raises(ApplicationFailure) as exc:
        calendar.is_trading_day(override_day)
    assert exc.value.failure.code == "CALENDAR_UNAVAILABLE"
    with pytest.raises(ApplicationFailure) as exc:
        calendar.trading_days(date(2026, 12, 31), override_day)
    assert exc.value.failure.code == "CALENDAR_UNAVAILABLE"
