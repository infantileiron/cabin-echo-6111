"""拆检记录对账与故障比例上下界（纯业务逻辑，不接触数据库）。

规则（与交接口径一致）：

* 拆检单按 ``submitted_at`` 排序逐条处理；同一台风机的第一张拆检单先采信，
  之后到达的普通拆检单不再改变结论，只保留记录。
* 两名检验员在同一时间点对同一台风机提交相反结论时，该台重新计为未定
  （``pending``），等待复核定案；若此前已有采信结论，该结论同时作废。
* 复核定案（``review``）到达后即终局：采信复核结论，之后的拆检单与复核均忽略。
* 晚到的拆检记录归回原班：班次由封存名单中该台首测所在班决定，不随提交时间改变。
* 拆检没做齐时给上下界：下界只算已定故障，上界把未定台也视为可能故障，
  分母始终是该班封存试运名单的台数。
"""
from collections import Counter

EVENT_SHEET = "inspection"
EVENT_REVIEW = "review"
VERDICT_FAULT = "fault"
VERDICT_OK = "ok"
STATUS_PENDING = "pending"
STATUS_FAULT = "fault"
STATUS_OK = "ok"
_STATUSES = {STATUS_PENDING, STATUS_FAULT, STATUS_OK}
_VERDICTS = {VERDICT_FAULT, VERDICT_OK}
_KINDS = {EVENT_SHEET, EVENT_REVIEW}


def _event_sort_key(event):
    """到达序：提交时间、事件类型（同刻拆检单先于复核）、事件 ID 保证全序。"""
    return (
        event["submitted_at"],
        0 if event["kind"] == EVENT_SHEET else 1,
        str(event.get("event_id", "")),
    )


def _validate(event):
    if event["kind"] not in _KINDS:
        raise ValueError(f"未知拆检事件类型: {event['kind']}")
    if event["verdict"] not in _VERDICTS:
        raise ValueError(f"未知拆检结论: {event['verdict']}")
    if not str(event.get("fan_id", "")):
        raise ValueError("拆检事件缺少 fan_id")
    if not str(event.get("inspector", "")):
        raise ValueError("拆检事件缺少 inspector")
    if not str(event.get("event_id", "")):
        raise ValueError("拆检事件缺少 event_id")


def reconcile(events):
    """把原始拆检/复核事件对账为每台风机的当前状态与采信轨迹。

    返回 ``{fan_id: {"status", "verdict", "source_event_id", "final",
    "conflict", "applied_event_ids", "ignored_event_ids"}}``。
    """
    ordered = sorted(events, key=_event_sort_key)
    for event in ordered:
        _validate(event)
    state = {}
    for event in ordered:
        fan_id = event["fan_id"]
        current = state.setdefault(fan_id, {
            "fan_id": fan_id, "status": STATUS_PENDING, "verdict": None,
            "source_event_id": None, "final": False, "conflict": False,
            "applied_event_ids": [], "ignored_event_ids": [],
        })
        if current["final"]:
            # 复核定案后一切晚到记录仅留痕，不改变结果。
            current["ignored_event_ids"].append(event["event_id"])
            continue
        if event["kind"] == EVENT_REVIEW:
            current["status"] = event["verdict"]
            current["verdict"] = event["verdict"]
            current["source_event_id"] = event["event_id"]
            current["final"] = True
            current["applied_event_ids"].append(event["event_id"])
            continue

        conflicting = _simultaneous_opposite(ordered, event)
        if conflicting:
            # 两人同时提交同台相反结论：重新算作未定，原采信结论作废。
            current["status"] = STATUS_PENDING
            current["verdict"] = None
            current["source_event_id"] = None
            current["conflict"] = True
            current["applied_event_ids"].append(event["event_id"])
            for other in conflicting:
                if other["event_id"] not in current["applied_event_ids"]:
                    current["applied_event_ids"].append(other["event_id"])
            continue

        if current["status"] == STATUS_PENDING and current["verdict"] is None:
            # 该台第一张到达的拆检单先采信。
            current["status"] = event["verdict"]
            current["verdict"] = event["verdict"]
            current["source_event_id"] = event["event_id"]
            current["applied_event_ids"].append(event["event_id"])
        else:
            current["ignored_event_ids"].append(event["event_id"])
    return state


def _simultaneous_opposite(ordered, event):
    """找出与 event 同刻、同台、结论相反且检验员不同的拆检单。"""
    if event["kind"] != EVENT_SHEET:
        return []
    return [
        other for other in ordered
        if other["kind"] == EVENT_SHEET
        and other["fan_id"] == event["fan_id"]
        and other["submitted_at"] == event["submitted_at"]
        and other["verdict"] != event["verdict"]
        and other["inspector"] != event["inspector"]
        and other["event_id"] != event["event_id"]
    ]


def _ratio(numerator, denominator):
    return round(numerator / denominator, 4) if denominator else None


def fault_bounds(roster, statuses):
    """按封存名单逐班汇总故障比例上下界。

    ``roster`` 为封存试运名单（含 fan_id、shift_id 的字典列表）；
    ``statuses`` 为 :func:`reconcile` 的结果。不在名单内的风机一律不计。
    """
    shifts = {}
    for entry in roster:
        shift = shifts.setdefault(entry["shift_id"], {
            "shift_id": entry["shift_id"], "roster_total": 0,
            "fault": 0, "ok": 0, "pending": 0, "unknown_fan": 0, "fan_ids": [],
        })
        shift["roster_total"] += 1
        shift["fan_ids"].append(entry["fan_id"])

    totals = Counter()
    for shift in shifts.values():
        for fan_id in shift["fan_ids"]:
            if fan_id not in statuses:
                # 封存名单内但一张拆检单都没到：与未定同属未决，单列便于追查。
                shift["unknown_fan"] += 1
                totals["unknown_fan"] += 1
                continue
            status = statuses[fan_id]["status"]
            if status not in _STATUSES:
                raise ValueError(f"未知对账状态: {status}")
            shift[status] += 1
            totals[status] += 1
        shift.pop("fan_ids")
        shift["lower_bound"] = _ratio(shift["fault"], shift["roster_total"])
        shift["upper_bound"] = _ratio(
            shift["fault"] + shift["pending"] + shift["unknown_fan"],
            shift["roster_total"],
        )
        shift["inspected"] = shift["fault"] + shift["ok"]

    overall_total = sum(shift["roster_total"] for shift in shifts.values())
    overall = {
        "shift_id": "ALL", "roster_total": overall_total,
        "fault": totals[STATUS_FAULT], "ok": totals[STATUS_OK],
        "pending": totals[STATUS_PENDING], "unknown_fan": totals["unknown_fan"],
    }
    overall["inspected"] = overall["fault"] + overall["ok"]
    overall["lower_bound"] = _ratio(overall["fault"], overall_total)
    overall["upper_bound"] = _ratio(
        overall["fault"] + overall["pending"] + overall["unknown_fan"], overall_total,
    )
    return {"shifts": [shifts[key] for key in sorted(shifts)], "overall": overall}
