"""接口级测试：内存 SQLite + 依赖覆盖，跑通 落账→同时冲突→复核定案→上下界 全流程。"""
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from src import inspections_api, reviews_api, runs_api
from src.business.demo import rows as demo_rows
from src.business.model import calculate
from src.storage import metadata


@pytest.fixture()
def client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata.create_all(engine)

    monkeypatch.setattr(runs_api, "engine", engine)
    monkeypatch.setattr(inspections_api, "engine", engine)
    monkeypatch.setattr(reviews_api, "engine", engine)
    monkeypatch.setattr("src.runs_api.notify_worker", lambda: None)

    analyst = {"email": "analyst@demo.local", "role": "analyst"}
    reviewer = {"email": "reviewer@demo.local", "role": "reviewer"}

    from src.main import app
    # FastAPI 在路由定义时已绑定 Depends，须用 dependency_overrides 才能替换鉴权。
    # 默认以复核员身份通过；reviewer-only 用例再临时改成 analyst 验证 403。
    app.dependency_overrides[runs_api.identity] = lambda: reviewer
    app.dependency_overrides[reviews_api.identity] = lambda: reviewer
    app.dependency_overrides[inspections_api.identity] = lambda: reviewer
    # 不用 with，避免触发 lifespan（其会连真实 PG/Redis）；engine 已在上方覆盖。
    test_client = TestClient(app)
    try:
        yield test_client, engine, analyst, reviewer
    finally:
        app.dependency_overrides.clear()


def _seed_succeeded_run(engine):
    result = calculate(demo_rows(), {})
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO runs (id, dataset_id, author, options, status, result) "
                "VALUES ('run-test-0001', 'd1', :author, '{}', 'succeeded', :result)"
            ),
            {"author": "analyst@demo.local", "result": json.dumps(result)},
        )
    return "run-test-0001", result


def _event(event_id, fan_id, verdict, at, kind="inspection", inspector="zhou", note=None):
    return {
        "event_id": event_id, "fan_id": fan_id, "kind": kind, "verdict": verdict,
        "inspector": inspector, "submitted_at": at.isoformat(), "note": note,
    }


def test_full_inspection_flow_conflict_then_review(client):
    test_client, engine, analyst, reviewer = client
    run_id, result = _seed_succeeded_run(engine)
    roster_fans = [entry["fan_id"] for entry in result["roster"]]
    fan_a, fan_b, fan_c = roster_fans  # am-1, am-1, am-2
    base = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)

    # 第一张拆检单先采信（晚到的相反单忽略）
    resp = test_client.post(f"/api/runs/{run_id}/inspections", json={"events": [
        _event("s1", fan_a, "fault", base),
        _event("s2", fan_a, "ok", base + timedelta(minutes=5), inspector="wang"),
    ]})
    assert resp.status_code == 201, resp.text
    assert resp.json()["recorded"] == 2

    # 两人同时提交同台相反结论 → 未定
    resp = test_client.post(f"/api/runs/{run_id}/inspections", json={"events": [
        _event("s3", fan_b, "fault", base + timedelta(minutes=10), inspector="zhou"),
        _event("s4", fan_b, "ok", base + timedelta(minutes=10), inspector="wang"),
    ]})
    assert resp.status_code == 201

    # 复核定案 fan_b = ok
    resp = test_client.post(f"/api/runs/{run_id}/inspections", json={"events": [
        _event("r1", fan_b, "ok", base + timedelta(minutes=20), kind="review", inspector="lead"),
    ]})
    assert resp.status_code == 201

    stats = test_client.get(f"/api/runs/{run_id}/inspection-stats").json()
    by_fan = {row["fan_id"]: row for row in stats["fan_statuses"]}
    assert by_fan[fan_a]["status"] == "fault" and by_fan[fan_a]["final"] is False
    assert by_fan[fan_b]["status"] == "ok" and by_fan[fan_b]["final"] is True
    assert by_fan[fan_c]["status"] == "pending"  # 一张拆检单都没有

    am1 = next(shift for shift in stats["shifts"] if shift["shift_id"] == "am-1")
    assert am1["roster_total"] == 2 and am1["fault"] == 1 and am1["ok"] == 1
    assert am1["lower_bound"] == 0.5 and am1["upper_bound"] == 0.5
    am2 = next(shift for shift in stats["shifts"] if shift["shift_id"] == "am-2")
    assert am2["unknown_fan"] == 1 and am2["lower_bound"] == 0.0 and am2["upper_bound"] == 1.0
    assert stats["overall"]["roster_total"] == 3

    # event_id 重复 → 409
    dup = test_client.post(f"/api/runs/{run_id}/inspections", json={"events": [
        _event("s1", fan_a, "ok", base + timedelta(hours=1)),
    ]})
    assert dup.status_code == 409

    # 名单外风机 → 422
    outside = test_client.post(f"/api/runs/{run_id}/inspections", json={"events": [
        _event("x1", "GHOST", "fault", base),
    ]})
    assert outside.status_code == 422


def test_only_reviewer_may_submit_review(client):
    test_client, engine, _, _ = client
    run_id, result = _seed_succeeded_run(engine)
    fan = result["roster"][0]["fan_id"]
    from src.main import app
    # 临时把身份换成 analyst：接口内联的角色校验应拒绝复核事件
    app.dependency_overrides[inspections_api.identity] = lambda: {
        "email": "analyst@demo.local", "role": "analyst",
    }
    resp = test_client.post(f"/api/runs/{run_id}/inspections", json={"events": [
        _event("r9", fan, "ok", datetime(2026, 12, 5, tzinfo=timezone.utc), kind="review"),
    ]})
    assert resp.status_code == 403
    # 普通拆检单 analyst 也能提交
    resp_ok = test_client.post(f"/api/runs/{run_id}/inspections", json={"events": [
        _event("s9", fan, "ok", datetime(2026, 12, 5, tzinfo=timezone.utc)),
    ]})
    assert resp_ok.status_code == 201


def test_plan_endpoint_exposes_frozen_roster(client):
    test_client, engine, _, _ = client
    run_id, result = _seed_succeeded_run(engine)
    resp = test_client.get(f"/api/plans/{run_id}")
    assert resp.status_code == 200
    assert [entry["fan_id"] for entry in resp.json()["roster"]] == [
        entry["fan_id"] for entry in result["roster"]
    ]
