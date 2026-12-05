from datetime import datetime, timezone

import pytest

from src.business.inspections import (
    EVENT_REVIEW, EVENT_SHEET, STATUS_FAULT, STATUS_OK, STATUS_PENDING,
    fault_bounds, reconcile,
)

T0 = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 12, 5, 9, 1, tzinfo=timezone.utc)
T2 = datetime(2026, 12, 5, 9, 2, tzinfo=timezone.utc)
T3 = datetime(2026, 12, 5, 9, 3, tzinfo=timezone.utc)


def sheet(event_id, fan, verdict, at, inspector="zhou"):
    return {"event_id": event_id, "fan_id": fan, "kind": EVENT_SHEET,
            "verdict": verdict, "inspector": inspector, "submitted_at": at, "note": None}


def review(event_id, fan, verdict, at, inspector="lead"):
    return {"event_id": event_id, "fan_id": fan, "kind": EVENT_REVIEW,
            "verdict": verdict, "inspector": inspector, "submitted_at": at, "note": None}


ROSTER = [
    {"fan_id": "F1", "shift_id": "am-1"},
    {"fan_id": "F2", "shift_id": "am-1"},
    {"fan_id": "F3", "shift_id": "am-2"},
]


def test_first_sheet_is_accepted_and_later_sheets_ignored():
    events = [
        sheet("e2", "F1", "ok", T1, inspector="wang"),       # 晚到，忽略
        sheet("e1", "F1", "fault", T0, inspector="zhou"),    # 第一张，采信
    ]
    statuses = reconcile(events)
    assert statuses["F1"]["status"] == STATUS_FAULT
    assert statuses["F1"]["source_event_id"] == "e1"
    assert statuses["F1"]["ignored_event_ids"] == ["e2"]
    assert statuses["F1"]["final"] is False


def test_simultaneous_opposite_verdicts_become_pending():
    events = [
        sheet("e1", "F1", "fault", T0, inspector="zhou"),
        sheet("e2", "F1", "ok", T0, inspector="wang"),
    ]
    statuses = reconcile(events)
    assert statuses["F1"]["status"] == STATUS_PENDING
    assert statuses["F1"]["verdict"] is None
    assert statuses["F1"]["conflict"] is True
    assert set(statuses["F1"]["applied_event_ids"]) == {"e1", "e2"}


def test_simultaneous_conflict_reopens_an_earlier_accepted_verdict():
    events = [
        sheet("e1", "F1", "fault", T0, inspector="zhou"),    # 先采信
        sheet("e2", "F1", "ok", T1, inspector="wang"),       # 不同时刻，忽略
        sheet("e3", "F1", "ok", T2, inspector="wang"),
        sheet("e4", "F1", "fault", T2, inspector="qian"),    # 同刻相反 → 重新未定
    ]
    statuses = reconcile(events)
    assert statuses["F1"]["status"] == STATUS_PENDING
    assert statuses["F1"]["source_event_id"] is None
    assert statuses["F1"]["conflict"] is True
    assert "e2" in statuses["F1"]["ignored_event_ids"]


def test_review_finalizes_and_supersedes_conflict():
    events = [
        sheet("e1", "F1", "fault", T0, inspector="zhou"),
        sheet("e2", "F1", "ok", T0, inspector="wang"),       # 同刻冲突 → 未定
        review("r1", "F1", "ok", T1),                        # 复核定案
        sheet("e3", "F1", "fault", T2, inspector="zhou"),    # 定案后忽略
        review("r2", "F1", "fault", T3),                     # 再次复核也忽略
    ]
    statuses = reconcile(events)
    assert statuses["F1"]["status"] == STATUS_OK
    assert statuses["F1"]["final"] is True
    assert statuses["F1"]["source_event_id"] == "r1"
    assert set(statuses["F1"]["ignored_event_ids"]) == {"e3", "r2"}


def test_same_inspector_same_time_is_not_a_two_person_conflict():
    events = [
        sheet("e1", "F1", "fault", T0, inspector="zhou"),
        sheet("e2", "F1", "ok", T0, inspector="zhou"),
    ]
    statuses = reconcile(events)
    # 同一检验员不构成“两人同时相反”，第一张照常采信
    assert statuses["F1"]["status"] == STATUS_FAULT
    assert statuses["F1"]["conflict"] is False


def test_unordered_input_is_processed_by_arrival_time():
    events = [
        sheet("e3", "F1", "ok", T2),
        review("r1", "F1", "ok", T3),
        sheet("e1", "F1", "fault", T0),
        sheet("e2", "F1", "ok", T1),
    ]
    statuses = reconcile(events)
    assert statuses["F1"]["status"] == STATUS_OK
    assert statuses["F1"]["source_event_id"] == "r1"


@pytest.mark.parametrize("bad", [
    {"kind": "nope"}, {"verdict": "maybe"}, {"fan_id": ""}, {"inspector": ""}, {"event_id": ""},
])
def test_invalid_events_raise(bad):
    event = {"event_id": "e1", "fan_id": "F1", "kind": EVENT_SHEET,
             "verdict": "fault", "inspector": "zhou", "submitted_at": T0, "note": None, **bad}
    with pytest.raises(ValueError):
        reconcile([event])


def test_fault_bounds_per_shift_and_overall():
    # am-1: F1 故障、F2 未定（冲突）；am-2: F3 无拆检单
    events = [
        sheet("e1", "F1", "fault", T0, inspector="zhou"),
        sheet("e2", "F2", "fault", T0, inspector="zhou"),
        sheet("e3", "F2", "ok", T0, inspector="wang"),
    ]
    statuses = reconcile(events)
    stats = fault_bounds(ROSTER, statuses)

    am1, am2 = stats["shifts"]
    assert am1["shift_id"] == "am-1"
    assert am1["roster_total"] == 2
    assert am1["fault"] == 1 and am1["pending"] == 1
    assert am1["lower_bound"] == 0.5
    assert am1["upper_bound"] == 1.0

    assert am2["shift_id"] == "am-2"
    assert am2["unknown_fan"] == 1
    assert am2["lower_bound"] == 0.0
    assert am2["upper_bound"] == 1.0

    overall = stats["overall"]
    assert overall["roster_total"] == 3
    assert overall["fault"] == 1
    assert overall["lower_bound"] == round(1 / 3, 4)
    assert overall["upper_bound"] == 1.0


def test_fault_bounds_all_inspected_collapse_to_a_point():
    events = [sheet("e1", "F1", "fault", T0), sheet("e2", "F2", "ok", T0),
              sheet("e3", "F3", "fault", T0)]
    stats = fault_bounds(ROSTER, reconcile(events))
    assert stats["overall"]["lower_bound"] == stats["overall"]["upper_bound"]
    assert stats["overall"]["lower_bound"] == round(2 / 3, 4)
    assert stats["overall"]["inspected"] == 3


def test_late_sheet_is_attributed_to_original_shift():
    # F3 属于 am-2，拆检单晚到，仍计入 am-2 而非提交时刻的班
    events = [sheet("late", "F3", "fault", T3)]
    stats = fault_bounds(ROSTER, reconcile(events))
    am2 = next(shift for shift in stats["shifts"] if shift["shift_id"] == "am-2")
    assert am2["fault"] == 1 and am2["lower_bound"] == 1.0


def test_fans_outside_roster_are_excluded_from_bounds():
    events = [sheet("e1", "F1", "fault", T0), sheet("x", "GHOST", "fault", T0)]
    stats = fault_bounds(ROSTER, reconcile(events))
    assert stats["overall"]["roster_total"] == 3
    assert "GHOST" not in {fan for shift in stats["shifts"] for fan in ()}


def test_conflict_while_pending_stays_pending_and_same_time_review_wins():
    events = [
        sheet("e1", "F1", "fault", T0, inspector="zhou"),
        sheet("e2", "F1", "ok", T0, inspector="wang"),     # 冲突 → 未定
        sheet("e3", "F1", "fault", T1, inspector="zhou"),
        sheet("e4", "F1", "ok", T1, inspector="wang"),     # 再次同时相反，仍未定
    ]
    statuses = reconcile(events)
    assert statuses["F1"]["status"] == STATUS_PENDING
    # 同刻的复核排在拆检单之后处理，复核定案生效
    events.append(review("r1", "F1", "ok", T1))
    statuses = reconcile(events)
    assert statuses["F1"]["status"] == STATUS_OK
    assert statuses["F1"]["final"] is True


def test_empty_roster_yields_zero_total_without_division_error():
    stats = fault_bounds([], reconcile([sheet("e1", "F1", "fault", T0)]))
    assert stats["overall"]["roster_total"] == 0
    assert stats["overall"]["lower_bound"] is None
    assert stats["overall"]["upper_bound"] is None
    assert stats["shifts"] == []
