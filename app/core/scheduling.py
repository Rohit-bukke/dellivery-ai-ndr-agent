"""Re-attempt scheduling rules derived from Dellivery's client brief.

Constraints:
- Re-attempts may be scheduled from today (offset 0) up to 3 days ahead (offset 3).
- No Sunday deliveries.
- Valid slots: morning, afternoon, evening.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.exceptions import SchedulingValidationError

VALID_SLOTS: tuple[str, ...] = ("morning", "afternoon", "evening")
SUNDAY_WEEKDAY = 6  # Python datetime.date.weekday(): Monday=0 ... Sunday=6


def local_today(tz_name: str = "Asia/Kolkata", now: datetime | None = None) -> date:
    """Return the current local calendar date in the given timezone."""
    tz = ZoneInfo(tz_name)
    ref = now.astimezone(tz) if now is not None else datetime.now(tz)
    return ref.date()


def valid_reattempt_dates(
    *,
    reference_date: date | None = None,
    max_days_ahead: int = 3,
    exclude_sundays: bool = True,
    tz_name: str = "Asia/Kolkata",
) -> list[date]:
    """List permissible re-attempt dates within [today, today + max_days_ahead]."""
    today = reference_date or local_today(tz_name)
    dates: list[date] = []
    for offset in range(0, max_days_ahead + 1):
        candidate = today + timedelta(days=offset)
        if exclude_sundays and candidate.weekday() == SUNDAY_WEEKDAY:
            continue
        dates.append(candidate)
    return dates


def validate_reattempt_schedule(
    requested_date: date,
    slot: str,
    *,
    reference_date: date | None = None,
    max_days_ahead: int = 3,
    exclude_sundays: bool = True,
    allowed_slots: tuple[str, ...] = VALID_SLOTS,
    tz_name: str = "Asia/Kolkata",
) -> tuple[date, str]:
    """Validate requested delivery date and slot against operational rules.

    Raises SchedulingValidationError if date is out of window, falls on Sunday,
    or uses an unsupported slot.
    """
    normalized_slot = slot.strip().lower()
    if normalized_slot not in allowed_slots:
        raise SchedulingValidationError(
            f"Invalid slot '{slot}'. Allowed slots: {', '.join(allowed_slots)}.",
            details={"slot": slot, "allowed_slots": list(allowed_slots)},
        )

    today = reference_date or local_today(tz_name)
    max_date = today + timedelta(days=max_days_ahead)

    if requested_date < today or requested_date > max_date:
        raise SchedulingValidationError(
            f"Requested date {requested_date.isoformat()} must be between "
            f"{today.isoformat()} and {max_date.isoformat()}.",
            details={
                "requested_date": requested_date.isoformat(),
                "min_date": today.isoformat(),
                "max_date": max_date.isoformat(),
            },
        )

    if exclude_sundays and requested_date.weekday() == SUNDAY_WEEKDAY:
        suggested = next(
            (
                d.isoformat()
                for d in valid_reattempt_dates(
                    reference_date=today,
                    max_days_ahead=max_days_ahead + 1,
                    exclude_sundays=True,
                )
                if d > requested_date
            ),
            None,
        )
        raise SchedulingValidationError(
            f"Sunday delivery is not allowed ({requested_date.isoformat()}).",
            details={
                "requested_date": requested_date.isoformat(),
                "reason": "SUNDAY_EXCLUDED",
                "next_available_date": suggested,
            },
        )

    return requested_date, normalized_slot


def resolve_day_offset_date(
    day_offset: int,
    *,
    reference_date: date | None = None,
    max_days_ahead: int = 3,
    exclude_sundays: bool = True,
    tz_name: str = "Asia/Kolkata",
) -> date:
    """Resolve a day offset (0..max_days_ahead) to a validated date."""
    today = reference_date or local_today(tz_name)
    if day_offset < 0 or day_offset > max_days_ahead:
        raise SchedulingValidationError(
            f"Day offset {day_offset} must be between 0 and {max_days_ahead}.",
            details={"day_offset": day_offset, "max_days_ahead": max_days_ahead},
        )
    candidate = today + timedelta(days=day_offset)
    if exclude_sundays and candidate.weekday() == SUNDAY_WEEKDAY:
        raise SchedulingValidationError(
            f"Day offset {day_offset} resolves to Sunday ({candidate.isoformat()}), "
            "which is not allowed.",
            details={"day_offset": day_offset, "requested_date": candidate.isoformat()},
        )
    return candidate
