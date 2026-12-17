"""Domain validation and business rules shared across roles."""

from __future__ import annotations

from datetime import datetime
from typing import Optional


def parse_dt(value: str) -> Optional[datetime]:
    """Parse common ISO date or datetime strings stored in SQLite."""
    if not value:
        return None
    cleaned = value.strip()
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def now_dt() -> datetime:
    """Return current local datetime."""
    return datetime.now()


def now_str() -> str:
    """Return formatted timestamp string for audit fields."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def is_slot_creation_active(exam_row: dict, reference: Optional[datetime] = None) -> tuple[bool, str]:
    """Check whether examiners may create new slots for this examination."""
    ref = reference or now_dt()
    if exam_row["status"] != "Slot Creation":
        return False, f"Slot creation is closed (exam status is '{exam_row['status']}')."
    start = parse_dt(exam_row["slot_creation_start"])
    end = parse_dt(exam_row["slot_creation_end"])
    if start and ref < start:
        return False, "Slot creation window has not started yet."
    if end and ref > end:
        return False, "Slot creation deadline has passed."
    return True, ""


def can_modify_slot_before_booking(exam_row: dict, reference: Optional[datetime] = None) -> tuple[bool, str]:
    """Examiners can edit or remove slots only before student booking starts."""
    ref = reference or now_dt()
    if exam_row["status"] in ("Booking Open", "Closed", "Completed"):
        return False, "Slots cannot be modified once booking has started or examination is closed."
    b_start = parse_dt(exam_row["booking_start"])
    if b_start and ref >= b_start:
        return False, "Slots cannot be modified after the booking start time."
    return True, ""


def is_booking_active(exam_row: dict, reference: Optional[datetime] = None) -> tuple[bool, str]:
    """Check whether students may book slots for this examination."""
    ref = reference or now_dt()
    if exam_row["status"] != "Booking Open":
        return False, f"Booking is not open (exam status is '{exam_row['status']}')."
    start = parse_dt(exam_row["booking_start"])
    end = parse_dt(exam_row["booking_end"])
    if start and ref < start:
        return False, "Booking window has not started yet."
    if end and ref > end:
        return False, "Booking deadline has passed."
    return True, ""


def can_cancel_booking(exam_row: dict, reference: Optional[datetime] = None) -> tuple[bool, str]:
    """Students may cancel a booking only before the booking deadline."""
    ref = reference or now_dt()
    if exam_row["status"] in ("Closed", "Completed"):
        return False, "Cannot cancel after the examination booking has been closed."
    end = parse_dt(exam_row["booking_end"])
    if end and ref > end:
        return False, "Cancellation deadline has passed."
    return True, ""
