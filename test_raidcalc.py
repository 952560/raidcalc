"""Unit tests for raidcalc. Run with:  pytest -q   (or  python -m pytest)"""
import math

import pytest

import raidcalc
from raidcalc import parse_size, humanize, calculate, degraded, main


# ---------------------------------------------------------------- parse_size
def test_parse_size_si_decimal():
    assert parse_size("1KB") == 1_000
    assert parse_size("100GB") == 100 * 1_000**3
    assert parse_size("2.4TB") == int(2.4 * 1_000**4)


def test_parse_size_binary():
    assert parse_size("1KiB") == 1_024
    assert parse_size("512MiB") == 512 * 1_024**2
    assert parse_size("8TiB") == 8 * 1_024**4


def test_parse_size_bare_bytes():
    assert parse_size("1024") == 1024
    assert parse_size("0") == 0


def test_parse_size_whitespace_and_case():
    assert parse_size("  1 GB ") == 1_000**3
    assert parse_size("1gb") == 1_000**3


def test_parse_size_rejects_garbage():
    for bad in ("", "abc", "12XYZ", "TB", "1.2.3GB"):
        with pytest.raises(ValueError):
            parse_size(bad)


# ------------------------------------------------------------------ humanize
def test_humanize_roundtrips():
    assert humanize(0) == "0 B"
    assert humanize(512) == "512 B"
    assert humanize(1024) == "1.00 KiB"
    assert humanize(2_147_483_648) == "2.00 GiB"  # 2 * 1024**3


# ----------------------------------------------------------------- calculate
def test_raid0_full_striping():
    r = calculate(10**12, 4, "raid0")
    assert r.usable_bytes == 4 * 10**12
    assert r.redundancy == 0
    assert r.efficiency == pytest.approx(1.0)


def test_raid1_mirror():
    r = calculate(10**12, 4, "raid1")
    assert r.usable_bytes == 10**12          # one copy is readable
    assert r.redundancy == 3                 # can lose 3, keep 1
    assert r.efficiency == pytest.approx(0.25)


def test_raid5():
    r = calculate(2.4 * 10**12, 6, "5")
    assert r.usable_bytes == 5 * 2.4 * 10**12
    assert r.redundancy == 1
    assert r.min_disks == 3
    assert r.efficiency == pytest.approx(5 / 6)


def test_raid6():
    r = calculate(8 * 10**12, 12, "6")
    assert r.usable_bytes == 10 * 8 * 10**12
    assert r.redundancy == 2
    assert r.min_disks == 4


def test_raid10():
    r = calculate(4 * 10**12, 4, "raid10")
    assert r.usable_bytes == 2 * 4 * 10**12
    assert r.redundancy == 2
    assert r.min_disks == 4


def test_raid_aliases():
    a = calculate(10**12, 5, "raid5")
    b = calculate(10**12, 5, "5")
    assert a.usable_bytes == b.usable_bytes


# ----------------------------------------------------------- error handling
def test_too_few_disks():
    with pytest.raises(ValueError, match="at least 4"):
        calculate(10**12, 2, "raid6")


def test_odd_raid10():
    with pytest.raises(ValueError, match="even"):
        calculate(10**12, 5, "raid10")


def test_unknown_raid():
    with pytest.raises(ValueError, match="unknown RAID"):
        calculate(10**12, 8, "raid7")


def test_nonpositive_inputs():
    with pytest.raises(ValueError):
        calculate(0, 4, "raid5")
    with pytest.raises(ValueError):
        calculate(10**12, 0, "raid5")


# ------------------------------------------------------------------ degraded
def test_degraded_raid5_survives_one():
    r = calculate(1_000_000_000_000, 6, "raid5")
    d = degraded(r, 1)
    assert d["survives"] is True
    assert d["usable_bytes"] == (6 - 1 - 1) * 1_000_000_000_000  # 4 drives of data


def test_degraded_raid5_dies_at_two():
    r = calculate(1_000_000_000_000, 6, "raid5")
    d = degraded(r, 2)
    assert d["survives"] is False
    assert d["usable_bytes"] == 0


def test_degraded_raid6_full_redundancy_capacity_zero():
    r = calculate(1_000_000_000_000, 4, "raid6")
    d = degraded(r, 2)
    assert d["survives"] is True          # 2 failures tolerated
    assert d["usable_bytes"] == 0         # all data drives gone, data still recoverable


def test_degraded_raid10_one_failure_keeps_capacity():
    r = calculate(1_000_000_000_000, 4, "raid10")
    d = degraded(r, 1)
    assert d["survives"] is True
    assert d["usable_bytes"] == 2 * 1_000_000_000_000  # capacity unchanged, redundancy down


def test_degraded_raid10_two_concentrated_failures():
    r = calculate(1_000_000_000_000, 4, "raid10")
    d = degraded(r, 2)                     # worst case: both failures hit one pair
    assert d["usable_bytes"] == 1 * 1_000_000_000_000


def test_degraded_raid0_single_failure_dead():
    r = calculate(1_000_000_000_000, 4, "raid0")
    d = degraded(r, 1)
    assert d["survives"] is False
    assert d["usable_bytes"] == 0


def test_degraded_invalid_inputs():
    r = calculate(1_000_000_000_000, 4, "raid5")
    with pytest.raises(ValueError):
        degraded(r, -1)
    with pytest.raises(ValueError):
        degraded(r, 99)                    # more failures than disks


# ----------------------------------------------------------------------- CLI
def test_cli_human_output(capsys):
    rc = main(["2.4TB", "x6", "--raid", "5"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "RAID 5" in out
    assert "10.91 TiB" in out or "12000000000000" in out


def test_cli_json_output(capsys):
    rc = main(["4TB", "x4", "--raid", "10", "--json"])
    import json
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["usable_bytes"] == 8_000_000_000_000
    assert data["raid"] == "RAID 10"


def test_cli_missing_count_returns_usage(capsys):
    rc = main(["2.4TB"])
    assert rc == 2
    assert "disk count" in capsys.readouterr().err


def test_cli_bad_raid_returns_error(capsys):
    rc = main(["1TB", "x2", "--raid", "999"])
    assert rc == 1
    assert "error:" in capsys.readouterr().err


def test_cli_fail_flag(capsys):
    rc = main(["2.4TB", "x6", "--raid", "5", "--fail", "1"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "Failure test" in out
    assert "survives 1 failed" in out
    assert "degraded usable" in out


def test_cli_fail_json(capsys):
    rc = main(["8TB", "x12", "--raid", "6", "--fail", "2", "--json"])
    import json
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["failure"]["survives"] is True
    # 12 disks of 8TB, RAID6, 2 failed: usable = (12 - 2 - 2) * 8TB = 8 * 8TB = 64TB
    assert data["failure"]["usable_bytes"] == (12 - 2 - 2) * 8 * 10**12
