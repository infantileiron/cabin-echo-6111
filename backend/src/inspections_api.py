from fastapi import APIRouter, Depends, HTTPException

from src.business.inspections import EVENT_REVIEW, fault_bounds, reconcile
from src.contracts import InspectionBatch
from src.inspections_store import add_events, find_duplicate_event_ids, list_events
from src.runs_api import require_run
from src.security import identity
from src.storage import engine

router = APIRouter(prefix="/api/runs")


def _succeeded_run(conn, run_id):
    run = require_run(conn, run_id, succeeded=True)
    roster = run["result"].get("roster")
    if not isinstance(roster, list):
        raise HTTPException(409, "Run result has no frozen trial roster")
    return run, roster


def _serialize(event):
    return {
        **event,
        "submitted_at": event["submitted_at"].isoformat(),
    }


@router.post("/{run_id}/inspections", status_code=201)
def record_inspections(run_id: str, payload: InspectionBatch, actor=Depends(identity)):
    events = payload.events
    if actor["role"] != "reviewer" and any(event.kind == EVENT_REVIEW for event in events):
        raise HTTPException(403, "Role required: reviewer (复核定案仅复核员可提交)")
    with engine.begin() as conn:
        _, roster = _succeeded_run(conn, run_id)
        roster_fans = {entry["fan_id"] for entry in roster}
        unknown = sorted({event.fan_id for event in events if event.fan_id not in roster_fans})
        if unknown:
            raise HTTPException(422, f"风机不在该班封存试运名单内: {', '.join(unknown)}")
        request_ids = [event.event_id for event in events]
        if len(set(request_ids)) != len(request_ids):
            raise HTTPException(422, "请求体内 event_id 重复")
        duplicates = sorted(find_duplicate_event_ids(conn, run_id, request_ids))
        if duplicates:
            raise HTTPException(409, f"event_id 已存在: {', '.join(duplicates)}")
        rows = [
            {
                "event_id": event.event_id, "fan_id": event.fan_id, "kind": event.kind,
                "verdict": event.verdict, "inspector": event.inspector,
                "submitted_at": event.submitted_at, "note": event.note,
            }
            for event in events
        ]
        add_events(conn, run_id, rows, actor["email"])
    return {"recorded": len(rows), "events": [_serialize(row) for row in rows]}


@router.get("/{run_id}/inspections")
def read_inspections(run_id: str, actor=Depends(identity)):
    with engine.connect() as conn:
        _succeeded_run(conn, run_id)
        events = list_events(conn, run_id)
    return {"run_id": run_id, "events": [_serialize(event) for event in events]}


@router.get("/{run_id}/inspection-stats")
def inspection_stats(run_id: str, actor=Depends(identity)):
    with engine.connect() as conn:
        _, roster = _succeeded_run(conn, run_id)
        events = list_events(conn, run_id)
    statuses = reconcile([
        {
            "event_id": event["event_id"], "fan_id": event["fan_id"], "kind": event["kind"],
            "verdict": event["verdict"], "inspector": event["inspector"],
            "submitted_at": event["submitted_at"], "note": event["note"],
        }
        for event in events
    ])
    fan_statuses = [
        {
            "fan_id": fan_id, "shift_id": entry["shift_id"],
            "first_test_case_id": entry["first_test_case_id"],
            "status": statuses.get(fan_id, {}).get("status", "pending"),
            "final": statuses.get(fan_id, {}).get("final", False),
            "conflict": statuses.get(fan_id, {}).get("conflict", False),
            "source_event_id": statuses.get(fan_id, {}).get("source_event_id"),
        }
        for entry in roster for fan_id in (entry["fan_id"],)
    ]
    bounds = fault_bounds(roster, statuses)
    return {"run_id": run_id, "roster_total": len(roster), "fan_statuses": fan_statuses, **bounds}
