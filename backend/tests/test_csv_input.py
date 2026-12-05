import pytest

from src.csv_input import FIELDS, canonicalize, parse_csv

BASE_HEADER = "case_id,cohort,fan_family,bench_batch,rpm,radial_mm_s,peak_hz,sound_dba"
BASE_ROW = "C-1,candidate,cage-a,BENCH-09,960,1.3,20.7,47.7"


def test_optional_columns_are_registered():
    assert {"fan_id", "shift_id", "test_seq"} <= set(FIELDS)


def test_csv_without_optional_columns_still_parses():
    records = parse_csv(f"{BASE_HEADER}\n{BASE_ROW}\n".encode())
    assert records[0]["fan_id"] is None
    assert records[0]["shift_id"] is None
    assert records[0]["test_seq"] is None


def test_csv_with_optional_columns_parses_types():
    header = f"{BASE_HEADER},fan_id,shift_id,test_seq"
    row = f"{BASE_ROW},FAN-1,am-1,2"
    records = parse_csv(f"{header}\n{row}\n".encode())
    assert records[0]["fan_id"] == "FAN-1"
    assert records[0]["shift_id"] == "am-1"
    assert records[0]["test_seq"] == 2.0


def test_blank_optional_cells_become_none():
    header = f"{BASE_HEADER},fan_id,shift_id,test_seq"
    row = f"{BASE_ROW},,,"
    records = parse_csv(f"{header}\n{row}\n".encode())
    assert records[0]["fan_id"] is None
    assert records[0]["test_seq"] is None


def test_canonicalize_roundtrip_keeps_optional_fields():
    records = parse_csv(
        f"{BASE_HEADER},fan_id,shift_id,test_seq\n{BASE_ROW},FAN-1,am-1,0\n".encode()
    )
    again = canonicalize(records)
    assert again[0]["fan_id"] == "FAN-1"
    assert again[0]["shift_id"] == "am-1"
    assert again[0]["test_seq"] == 0.0


def test_unknown_column_rejected():
    with pytest.raises(ValueError, match="unexpected or missing"):
        parse_csv(f"{BASE_HEADER},surprise\n{BASE_ROW},x\n".encode())
