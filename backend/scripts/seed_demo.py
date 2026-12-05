import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from src.accounts import accounts, ensure_account, get_account
from src.business.demo import rows
from src.csv_input import canonicalize
from src.datasets import save_dataset
from src.inspections_store import add_events, find_duplicate_event_ids
from src.runs import runs
from src.security import ROLES, hash_password
from src.storage import engine, initialize

PASSWORD = "Yangfan-demo-2026"
DEMO_RUN_ID = "demo-run-0000000000000000000000000001"


def seed():
    demo = canonicalize(rows())
    base = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)
    with engine.begin() as conn:
        for role in ROLES:
            email = f"{role}@demo.local"
            if get_account(conn, email) is None:
                ensure_account(conn, email, role, hash_password(PASSWORD))
        dataset, _ = save_dataset(conn, "demo.csv", demo, "seed")
        count = conn.execute(select(func.count()).select_from(accounts)).scalar_one()
    run_id = seed_demo_run(dataset["id"], base)
    return {"accounts": count, "dataset_id": dataset["id"], "size": len(demo),
            "checksum": dataset["checksum"], "run_id": run_id}


def seed_demo_run(dataset_id, base):
    """复跑可重复：成功 run 已存在则只补缺失的演示拆检事件。"""
    from src.worker import evaluate

    result = evaluate(canonicalize(rows()), {})
    with engine.begin() as conn:
        if conn.execute(select(runs).where(runs.c.id == DEMO_RUN_ID)).mappings().one_or_none() is None:
            conn.execute(runs.insert().values(
                id=DEMO_RUN_ID, dataset_id=dataset_id,
                author="seed", options={}, status="succeeded", result=result,
            ))
        events = _demo_events(result["roster"], base)
        duplicates = find_duplicate_event_ids(conn, DEMO_RUN_ID, [e["event_id"] for e in events])
        fresh = [event for event in events if event["event_id"] not in duplicates]
        if fresh:
            add_events(conn, DEMO_RUN_ID, fresh, "seed")
    return DEMO_RUN_ID


def _demo_events(roster, base):
    """覆盖三种状态：首单故障（晚到单忽略）、同时冲突后复核定案、无拆检单。"""
    if len(roster) < 2:
        return []
    fault_fan, conflict_fan = roster[0]["fan_id"], roster[1]["fan_id"]
    return [
        {
            "event_id": "demo-sheet-1", "fan_id": fault_fan, "kind": "inspection",
            "verdict": "fault", "inspector": "zhou", "submitted_at": base, "note": "首张拆检单",
        },
        {
            "event_id": "demo-sheet-2", "fan_id": fault_fan, "kind": "inspection",
            "verdict": "ok", "inspector": "wang", "submitted_at": base + timedelta(minutes=5),
            "note": "晚到，不覆盖首单",
        },
        {
            "event_id": "demo-sheet-3", "fan_id": conflict_fan, "kind": "inspection",
            "verdict": "fault", "inspector": "zhou", "submitted_at": base + timedelta(minutes=10),
            "note": None,
        },
        {
            "event_id": "demo-sheet-4", "fan_id": conflict_fan, "kind": "inspection",
            "verdict": "ok", "inspector": "wang", "submitted_at": base + timedelta(minutes=10),
            "note": None,
        },
        {
            "event_id": "demo-review-1", "fan_id": conflict_fan, "kind": "review",
            "verdict": "ok", "inspector": "lead", "submitted_at": base + timedelta(minutes=20),
            "note": "复核定案",
        },
    ]


if __name__ == "__main__":
    initialize()
    print(json.dumps(seed()))
