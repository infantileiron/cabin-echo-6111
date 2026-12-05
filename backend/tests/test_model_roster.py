import pytest

from src.business.demo import rows as demo_rows
from src.business.model import DEFAULT_SHIFT, TRIAL_ACTION, calculate


def _result():
    return calculate(demo_rows(), {})


def test_demo_roster_only_contains_first_test_trial_fans():
    result = _result()
    fan_ids = [entry["fan_id"] for entry in result["roster"]]
    # CE-09 是 FAN-CE-01 的复测（也通过），但名单不新增；CE-10 复测通过但首测隔离，不入名单
    assert fan_ids == ["FAN-CE-01", "FAN-CE-04", "FAN-CE-08"]
    assert result["metrics"]["candidate_fans"] == 8
    assert result["metrics"]["candidate_rows"] == 11
    assert result["metrics"]["roster_total"] == 3


def test_same_fan_retest_counts_as_one_fan():
    result = _result()
    by_fan = {}
    for item in result["items"]:
        by_fan.setdefault(item["fan_id"], []).append(item)
    ce03 = by_fan["FAN-CE-03"]
    assert {row["case_id"] for row in ce03} == {"CE-03", "CE-08"}
    first = next(row for row in ce03 if row["is_first_test"])
    assert first["case_id"] == "CE-03"
    assert all(not row["is_first_test"] for row in ce03 if row["case_id"] != "CE-03")
    # 首测未通过，整台不进名单
    assert "FAN-CE-03" not in {entry["fan_id"] for entry in result["roster"]}


def test_first_test_participant_history_is_excluded_from_fitting():
    result = _result()
    # FAN-CE-01 / FAN-CE-03 的历史读数覆盖 2 个参考批 × 3 档位 × 10 条 = 60 条/台
    assert result["metrics"]["excluded_history_rows"] == 120
    for envelope in result["metrics"]["envelopes"]:
        # 剔除后只剩 4 个参考批，拟合集每个档位 20 条
        assert envelope["train_rows"] == 20
        assert envelope["calibration_rows"] == 20


def test_roster_shift_comes_from_first_test_row():
    result = _result()
    shifts = {entry["fan_id"]: entry["shift_id"] for entry in result["roster"]}
    assert shifts == {"FAN-CE-01": "am-1", "FAN-CE-04": "am-1", "FAN-CE-08": "am-2"}
    ce01 = next(entry for entry in result["roster"] if entry["fan_id"] == "FAN-CE-01")
    assert ce01["retest_rows"] == ["CE-09"]


def test_roster_entries_point_to_real_first_test_dispositions():
    result = _result()
    first_case_ids = {
        item["case_id"] for item in result["items"] if item["is_first_test"]
    }
    for entry in result["roster"]:
        assert entry["first_test_case_id"] in first_case_ids
        assert entry["action"] == TRIAL_ACTION


def test_optional_columns_default_when_absent():
    raw = [dict(row) for row in demo_rows()]
    for row in raw:
        row.pop("fan_id", None)
        row.pop("shift_id", None)
        row.pop("test_seq", None)
    result = calculate(raw, {})
    # 无 fan_id 时退回 case_id，11 条候查行即 11 台；缺省班次统一 default
    assert result["metrics"]["candidate_fans"] == 11
    assert set(result["metrics"]["roster_by_shift"]) == {DEFAULT_SHIFT}


def test_negative_test_seq_rejected():
    raw = [dict(row) for row in demo_rows()]
    raw[0]["test_seq"] = -1
    with pytest.raises(ValueError, match="test_seq"):
        calculate(raw, {})


def test_first_test_uses_lowest_test_seq_not_case_order():
    raw = [dict(row) for row in demo_rows()]
    # 新增一条 case_id 字典序更靠后、但 test_seq 更小的记录，验证首测按序次而非字典序
    extra = next(row for row in raw if row["case_id"] == "CE-04").copy()
    extra.update({"case_id": "ZZ-EARLY", "test_seq": 0, "bench_batch": "BENCH-11"})
    original = next(row for row in raw if row["case_id"] == "CE-04")
    original["test_seq"] = 2
    raw.append(extra)
    result = calculate(raw, {})
    fan = next(item for item in result["items"] if item["fan_id"] == "FAN-CE-04"
               and item["is_first_test"])
    assert fan["case_id"] == "ZZ-EARLY"
    # 同序次时回退到 case_id 的稳定性由另一条断言覆盖
    tie_raw = [dict(row) for row in demo_rows()]
    tie_extra = next(row for row in tie_raw if row["case_id"] == "CE-04").copy()
    tie_extra.update({"case_id": "ZZ-TIE", "test_seq": 0, "bench_batch": "BENCH-11"})
    tie_raw.append(tie_extra)
    tie_result = calculate(tie_raw, {})
    tie_fan = next(item for item in tie_result["items"]
                   if item["fan_id"] == "FAN-CE-04" and item["is_first_test"])
    assert tie_fan["case_id"] == "CE-04"
