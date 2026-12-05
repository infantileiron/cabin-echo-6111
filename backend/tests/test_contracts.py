from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from src.contracts import InspectionBatch

T0 = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)


def _event(**overrides):
    base = {
        "event_id": "e1", "fan_id": "FAN-1", "kind": "inspection",
        "verdict": "fault", "inspector": "zhou", "submitted_at": T0, "note": None,
    }
    base.update(overrides)
    return base


def test_batch_accepts_sheet_and_review():
    batch = InspectionBatch(events=[_event(), _event(event_id="e2", kind="review", verdict="ok")])
    assert len(batch.events) == 2
    assert batch.events[1].submitted_at.tzinfo is not None


def test_batch_rejects_unknown_kind_or_verdict():
    with pytest.raises(ValidationError):
        InspectionBatch(events=[_event(kind="telephone")])
    with pytest.raises(ValidationError):
        InspectionBatch(events=[_event(verdict="maybe")])


def test_batch_rejects_empty_and_oversized():
    with pytest.raises(ValidationError):
        InspectionBatch(events=[])
    with pytest.raises(ValidationError):
        InspectionBatch(events=[_event(event_id=f"e{i}") for i in range(101)])


def test_batch_rejects_naive_datetime_and_extra_fields():
    with pytest.raises(ValidationError):
        InspectionBatch(events=[_event(submitted_at=datetime(2026, 12, 5, 9, 0))])
    with pytest.raises(ValidationError):
        InspectionBatch(events=[_event(extra="nope")])


def test_note_is_optional_but_bounded():
    assert InspectionBatch(events=[_event()]).events[0].note is None
    with pytest.raises(ValidationError):
        InspectionBatch(events=[_event(note="x" * 501)])
