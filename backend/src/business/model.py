from collections import Counter, defaultdict
from math import isfinite

from .disposition import classify
from .envelopes import fit_envelope, speed_level

DEFAULT_SHIFT = "default"
TRIAL_ACTION = "交台架负责人复核试运"


def _normalized(row):
    """补齐可选列并校验，返回带统一 fan_id/shift_id/test_seq 的新行。"""
    fan_id = row.get("fan_id") or row["case_id"]
    shift_id = row.get("shift_id") or DEFAULT_SHIFT
    test_seq = row.get("test_seq")
    test_seq = 0 if test_seq is None else int(test_seq)
    if test_seq < 0:
        raise ValueError(f"{row['case_id']} test_seq 不能为负")
    if not isinstance(fan_id, str) or not fan_id.strip():
        raise ValueError(f"{row['case_id']} fan_id 不能为空")
    if not isinstance(shift_id, str) or not shift_id.strip():
        raise ValueError(f"{row['case_id']} shift_id 不能为空")
    return {**row, "fan_id": fan_id, "shift_id": shift_id, "test_seq": test_seq}


def _first_test_rows(candidates):
    """每台风机（fan_id）按 test_seq、case_id 取首测行；同台跨批复测只算一台。"""
    earliest = {}
    for row in candidates:
        key = row["fan_id"]
        if key not in earliest or (row["test_seq"], row["case_id"]) < (
            earliest[key]["test_seq"], earliest[key]["case_id"]
        ):
            earliest[key] = row
    return earliest


def calculate(rows, options):
    fraction = options.get("tail_fraction", .10)
    if set(options) - {"tail_fraction"}:
        raise ValueError("只支持 tail_fraction 参数")
    if isinstance(fraction, bool) or not isinstance(fraction, (int, float)) or not isfinite(fraction) or not .03 <= fraction <= .30:
        raise ValueError("tail_fraction 须在 0.03 至 0.30 之间")
    if not 45 <= len(rows) <= 3200:
        raise ValueError("风机包络需要 45 至 3,200 条台架样本")

    normalized = [_normalized(row) for row in sorted(rows, key=lambda r: r["case_id"])]
    history_rows, candidates = defaultdict(list), []
    for row in normalized:
        if not (100 <= row["rpm"] <= 6000 and 0 <= row["radial_mm_s"] <= 30
                and 0 < row["peak_hz"] <= 800 and 20 <= row["sound_dba"] <= 125):
            raise ValueError(f"{row['case_id']} 台架读数超量程")
        speed = speed_level(row["rpm"])
        if row["cohort"] == "candidate":
            candidates.append(row)
        elif speed is not None:
            history_rows[row["fan_family"], speed].append(row)
    if not candidates:
        raise ValueError("请提供待查运行记录")

    first_tests = _first_test_rows(candidates)
    # 参加首测的风机：其历史读数（无论批次）一并从拟合和校准中剔除。
    participant_fans = set(first_tests)
    current_batches = {(row["fan_family"], row["bench_batch"]) for row in candidates}

    envelopes = {}
    excluded_history_rows = 0
    for (family, speed), rows_at_speed in sorted(history_rows.items()):
        reference = [
            row for row in rows_at_speed
            if (family, row["bench_batch"]) not in current_batches
            and row["fan_id"] not in participant_fans
        ]
        excluded_history_rows += len(rows_at_speed) - len(reference)
        envelope = fit_envelope(reference, fraction)
        if envelope:
            envelopes[family, speed] = envelope
    if not envelopes:
        raise ValueError("至少一个同规格同档位需要 4 个参考批、20 条拟合记录与 10 条校准记录")

    items = []
    for row in candidates:
        item = classify(row, envelopes)
        first = first_tests[row["fan_id"]]
        item.update({
            "fan_id": row["fan_id"], "shift_id": row["shift_id"],
            "test_seq": row["test_seq"], "is_first_test": row["case_id"] == first["case_id"],
            "first_test_case_id": first["case_id"],
        })
        items.append(item)

    # 开班按首测判读封存试运名单；复测行即使通过也不新增名单台数。
    roster = []
    for fan_id in sorted(participant_fans):
        first = first_tests[fan_id]
        first_item = next(item for item in items if item["case_id"] == first["case_id"])
        if first_item["action"] == TRIAL_ACTION:
            roster.append({
                "fan_id": fan_id, "shift_id": first["shift_id"],
                "first_test_case_id": first["case_id"],
                "fan_family": first["fan_family"],
                "speed_level_rpm": first_item["speed_level_rpm"],
                "action": first_item["action"], "evidence": first_item["evidence"],
                "retest_rows": sorted(
                    item["case_id"] for item in items
                    if item["fan_id"] == fan_id and not item["is_first_test"]
                ),
            })

    return {"metrics": {
        "tail_fraction": fraction,
        "envelopes": [dict(fan_family=family, speed_level_rpm=speed, **e.detail)
                      for (family, speed), e in envelopes.items()],
        "action_counts": dict(Counter(row["action"] for row in items)),
        "candidate_fans": len(participant_fans),
        "candidate_rows": len(candidates),
        "excluded_history_rows": excluded_history_rows,
        "roster_total": len(roster),
        "roster_by_shift": dict(Counter(entry["shift_id"] for entry in roster)),
    }, "items": items, "roster": roster}
