from random import Random


def rows():
    rng = Random(5318)
    out = []
    # 历史读数：最后两批（REF-04/REF-05）归属将要参加首测的风机，
    # 用于验证“参加首测的风机，连历史读数也从拟合和校准剔除”。
    participant_fans = {"FAN-CE-01", "FAN-CE-03"}
    for family_idx, family in enumerate(("cage-a", "cage-b")):
        for rpm in (720, 960, 1200):
            for batch in range(6):
                for i in range(10):
                    wind_branch = i % 2
                    primary = 1.15 + 0.00065 * (rpm - 720) + 0.13 * family_idx
                    actual = rpm + rng.randint(-17, 16)
                    fan_id = (
                        f"FAN-CE-01" if batch == 4 else
                        f"FAN-CE-03" if batch == 5 else
                        f"H-{family}-{batch}-{i:02d}"
                    )
                    out.append(_row(
                        f"CH-{family}-{rpm}-{batch}-{i:02d}", "history", family,
                        f"REF-{batch:02d}", actual,
                        round(rng.gauss(primary + 0.52 * wind_branch, .12), 3),
                        round(actual / 60 * rng.gauss(1.29 + 0.43 * wind_branch, .045), 3),
                        round(rng.gauss(47 + 4.3 * wind_branch + (rpm - 720) / 305, .85), 3),
                        fan_id=fan_id,
                    ))
    # 候查件：fan_id 标识同一台风机，shift_id 归班，test_seq 区分首测/跨批复测。
    candidates = [
        # fan_id, case_id, family, batch, shift, test_seq, rpm, velocity, hz, dba
        ("FAN-CE-01", "CE-01", "cage-a", "BENCH-09", "am-1", 0, 960, 1.31, 20.7, 47.7),
        ("FAN-CE-02", "CE-02", "cage-a", "BENCH-09", "am-1", 0, 954, 2.70, 15.9, 55.0),
        ("FAN-CE-03", "CE-03", "cage-b", "BENCH-09", "am-1", 0, 1204, 2.05, 14.0, 70.0),
        ("FAN-CE-04", "CE-04", "cage-b", "BENCH-09", "am-1", 0, 729, 1.30, 15.68, 47.4),
        ("FAN-CE-05", "CE-05", "slim-z", "BENCH-09", "am-2", 0, 960, 1.50, 23.0, 51.0),
        ("FAN-CE-06", "CE-06", "cage-a", "BENCH-09", "am-2", 0, 722, 3.50, 21.0, 67.0),
        ("FAN-CE-07", "CE-07", "cage-a", "BENCH-09", "am-2", 0, 1750, 1.40, 29.0, 52.0),
        # 同台跨批复测：CE-08 是 CE-03 的同档位复测，CE-09 是 CE-01 的复测；
        # 封存名单只按首测判读，复测行不新增台数。
        ("FAN-CE-03", "CE-08", "cage-b", "BENCH-10", "am-1", 1, 1201, 2.02, 13.9, 69.4),
        ("FAN-CE-01", "CE-09", "cage-a", "BENCH-10", "am-1", 1, 958, 1.34, 20.5, 48.0),
        # 首测隔离后复测合格：仍不进名单（名单按首测判读封存）。
        ("FAN-CE-06", "CE-10", "cage-a", "BENCH-10", "am-2", 1, 724, 1.45, 16.2, 48.5),
        # am-2 班首测即通过的风机，保证两个班都有封存名单可统计故障上下界。
        ("FAN-CE-08", "CE-11", "cage-a", "BENCH-09", "am-2", 0, 724, 1.30, 16.0, 48.0),
    ]
    for fan_id, case_id, family, batch, shift, test_seq, rpm, velocity, hz, dba in candidates:
        out.append(_row(case_id, "candidate", family, batch, rpm, velocity, hz, dba,
                        fan_id=fan_id, shift_id=shift, test_seq=test_seq))
    return out


def _row(case_id, cohort, family, batch, rpm, velocity, hz, dba,
         fan_id=None, shift_id=None, test_seq=None):
    row = {
        "case_id": case_id, "cohort": cohort, "fan_family": family, "bench_batch": batch,
        "rpm": rpm, "radial_mm_s": velocity, "peak_hz": hz, "sound_dba": dba,
    }
    if fan_id is not None:
        row["fan_id"] = fan_id
    if shift_id is not None:
        row["shift_id"] = shift_id
    if test_seq is not None:
        row["test_seq"] = test_seq
    return row
