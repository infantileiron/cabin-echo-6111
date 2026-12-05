from uuid import uuid4

from sqlalchemy import Column, DateTime, ForeignKey, String, Table, UniqueConstraint, func, select

from src.audit import record
from src.runs import runs
from src.storage import metadata

inspection_events = Table(
    "inspection_events", metadata,
    Column("id", String(32), primary_key=True),
    Column("run_id", ForeignKey(runs.c.id), nullable=False, index=True),
    Column("event_id", String(80), nullable=False),
    Column("fan_id", String(150), nullable=False, index=True),
    Column("kind", String(20), nullable=False),
    Column("verdict", String(20), nullable=False),
    Column("inspector", String(150), nullable=False),
    Column("submitted_at", DateTime(timezone=True), nullable=False),
    Column("note", String(500)),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),
    UniqueConstraint("run_id", "event_id", name="uq_inspection_event_per_run"),
)
PUBLIC = (
    "event_id", "fan_id", "kind", "verdict", "inspector", "submitted_at", "note",
)


def find_duplicate_event_ids(conn, run_id, event_ids):
    """返回请求里与已落账事件冲突的 event_id。"""
    if not event_ids:
        return set()
    statement = select(inspection_events.c.event_id).where(
        inspection_events.c.run_id == run_id,
        inspection_events.c.event_id.in_(event_ids),
    )
    return set(conn.execute(statement).scalars())


def add_events(conn, run_id, events, actor):
    """调用方须先用 find_duplicate_event_ids 去重；整批在同一事务落账并审计。"""
    for event in events:
        conn.execute(inspection_events.insert().values(
            id=uuid4().hex, run_id=run_id,
            submitted_at=event["submitted_at"],
            **{key: event[key] for key in PUBLIC if key != "submitted_at"},
        ))
    record(conn, actor, "inspection_events_recorded", run_id)


def list_events(conn, run_id):
    statement = (
        select(*(inspection_events.c[key] for key in PUBLIC))
        .where(inspection_events.c.run_id == run_id)
        .order_by(inspection_events.c.submitted_at, inspection_events.c.id)
    )
    return [dict(row) for row in conn.execute(statement).mappings()]
