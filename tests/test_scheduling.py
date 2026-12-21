"""Tests for re-attempt scheduling window, slots, and Sunday exclusion."""

from __future__ import annotations

from datetime import date

import pytest

from app.core.exceptions import SchedulingValidationError
from app.core.scheduling import (
    resolve_day_offset_date,
    valid_reattempt_dates,
    validate_reattempt_schedule,
)


def test_sunday_date_is_rejected_with_next_available_date() -> None:
    friday = date(2026, 12, 18)
    sunday = date(2026, 12, 20)
    with pytest.raises(SchedulingValidationError) as exc_info:
        validate_reattempt_schedule(sunday, "morning", reference_date=friday)
    assert exc_info.value.details["reason"] == "SUNDAY_EXCLUDED"
    assert exc_info.value.details["next_available_date"] == "2026-12-21"


def test_valid_dates_skip_sunday_across_weekend() -> None:
    friday = date(2026, 12, 18)
    dates = valid_reattempt_dates(reference_date=friday, max_days_ahead=3, exclude_sundays=True)
    # Fri 18, Sat 19, (skip Sun 20), Mon 21
    assert dates == [date(2026, 12, 18), date(2026, 12, 19), date(2026, 12, 21)]
    assert all(d.weekday() != 6 for d in dates)


def test_out_of_window_and_invalid_slot_rejected() -> None:
    monday = date(2026, 12, 21)
    with pytest.raises(SchedulingValidationError):
        validate_reattempt_schedule(date(2026, 12, 20), "morning", reference_date=monday)
    with pytest.raises(SchedulingValidationError):
        validate_reattempt_schedule(date(2026, 12, 25), "morning", reference_date=monday)
    with pytest.raises(SchedulingValidationError):
        validate_reattempt_schedule(date(2026, 12, 22), "midnight", reference_date=monday)


def test_day_offset_sunday_rejected() -> None:
    saturday = date(2026, 12, 19)
    with pytest.raises(SchedulingValidationError):
        resolve_day_offset_date(1, reference_date=saturday)  # Sunday
    assert resolve_day_offset_date(2, reference_date=saturday) == date(2026, 12, 21)
