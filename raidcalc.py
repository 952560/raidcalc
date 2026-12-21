#!/usr/bin/env python3
"""raidcalc — a tiny RAID / storage capacity estimator.

Given a set of identical disks and a RAID level, it computes raw capacity,
usable capacity, and how many disk failures the array survives.

Only the Python standard library is used, so it runs anywhere Python 3 does.

Usage:
    python raidcalc.py 2.4TB x6 --raid 5
    python raidcalc.py 8TB x12 --raid 6 --spares 2
    python raidcalc.py 4TB x4 --raid 10 --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, asdict

# ---------------------------------------------------------------------------
# Size parsing / formatting
# ---------------------------------------------------------------------------

# Suffix -> multiplier (bytes). Case-insensitive lookup.
_UNITS = {
    "b": 1,
    "kb": 1_000, "mb": 1_000**2, "gb": 1_000**3, "tb": 1_000**4, "pb": 1_000**5,
    "kib": 1_024, "mib": 1_024**2, "gib": 1_024**3, "tib": 1_024**4, "pib": 1_024**5,
}

_SIZE_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]*)\s*$")


def parse_size(text: str) -> int:
    """Parse a human-readable size into an ``int`` number of bytes.

    Accepts ``100GB``, ``2.4TB``, ``512MiB``, ``1024`` (raw bytes), etc.
    SI units (KB..PB) are decimal (base 1000); binary units (KiB..PiB) use base 1024.
    """
    m = _SIZE_RE.match(str(text))
    if not m:
        raise ValueError(f"cannot parse size: {text!r}")
    number = float(m.group(1))
    unit = (m.group(2) or "B").lower()
    if unit not in _UNITS:
        raise ValueError(f"unknown size unit: {unit!r} (in {text!r})")
    return int(round(number * _UNITS[unit]))


def humanize(nbytes: int) -> str:
    """Format a byte count as a compact binary (base-1024) human string."""
    value = float(nbytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
        if value < 1024 or unit == "PiB":
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.2f} {unit}"
        value /= 1024
    return f"{nbytes} B"


# ---------------------------------------------------------------------------
# RAID model
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Result:
    """A computed storage scenario."""
    raid: str
    disks: int
    disk_bytes: int
    raw_bytes: int
    usable_bytes: int
    min_disks: int
    redundancy: int          # max simultaneous disk failures the array survives
    efficiency: float        # usable / raw, 0.0 .. 1.0


# spec: (min_disks, usable_bytes as a function of count & size)
_RAID = {
    "0": {
        "min_disks": 2,
        "usable": lambda n, s: n * s,
        "redundancy": lambda n: 0,
    },
    "1": {
        "min_disks": 2,
        "usable": lambda n, s: s,          # N-way mirror: 1 copy is readable
        "redundancy": lambda n: n - 1,
    },
    "5": {
        "min_disks": 3,
        "usable": lambda n, s: (n - 1) * s,
        "redundancy": lambda n: 1,
    },
    "6": {
        "min_disks": 4,
        "usable": lambda n, s: (n - 2) * s,
        "redundancy": lambda n: 2,
    },
    "10": {
        "min_disks": 4,
        "usable": lambda n, s: (n // 2) * s,
        "redundancy": lambda n: n // 2,
    },
}

_ALIASES = {
    "raid0": "0", "raid1": "1", "raid5": "5", "raid6": "6",
    "raid10": "10", "raid01": "10", "0": "0", "1": "1", "5": "5", "6": "6", "10": "10",
}


def _normalize_raid(raid: str) -> str:
    key = str(raid).strip().lower()
    if key not in _ALIASES:
        valid = ", ".join(sorted({"raid" + v for v in ("0", "1", "5", "6", "10")}))
        raise ValueError(f"unknown RAID level: {raid!r} (expected one of: {valid})")
    return _ALIASES[key]


def calculate(disk_bytes: int, disks: int, raid: str) -> Result:
    """Compute the storage scenario for ``disks`` drives of ``disk_bytes`` each.

    Raises :class:`ValueError` for invalid inputs (unknown RAID, too few disks,
    odd count for RAID 10, or non-positive usable capacity).
    """
    if disk_bytes <= 0:
        raise ValueError("disk size must be a positive number of bytes")
    if disks <= 0:
        raise ValueError("disk count must be at least 1")

    level = _normalize_raid(raid)
    spec = _RAID[level]
    min_disks = spec["min_disks"]
    if disks < min_disks:
        raise ValueError(
            f"RAID {level} needs at least {min_disks} disks (got {disks})"
        )
    if level == "10" and disks % 2 != 0:
        raise ValueError("RAID 10 needs an even number of disks")

    usable = spec["usable"](disks, disk_bytes)
    if usable <= 0:
        raise ValueError("computed usable capacity is not positive")

    raw = disks * disk_bytes
    return Result(
        raid=f"RAID {level}" if level != "10" else "RAID 10",
        disks=disks,
        disk_bytes=disk_bytes,
        raw_bytes=raw,
        usable_bytes=usable,
        min_disks=min_disks,
        redundancy=spec["redundancy"](disks),
        efficiency=usable / raw,
    )


def _level_of(result: Result) -> str:
    """Bare RAID level from a Result (e.g. 'RAID 10' -> '10', 'RAID 5' -> '5')."""
    r = result.raid.strip()
    if r.lower().startswith("raid"):
        return r[4:].strip()
    return r


def degraded(result: Result, fail_n: int) -> dict:
    """Model the array with ``fail_n`` disks failed (worst-case packing, no spares).

    ``survives`` is always correct (from the precomputed ``redundancy``).
    ``usable_bytes`` is the capacity still served while degraded; it can be 0
    even in a surviving array (e.g. RAID 6 at full redundancy), meaning the
    data is still recoverable and rebuild restores it.
    """
    if fail_n < 0:
        raise ValueError("number of failed disks must be >= 0")
    if fail_n > result.disks:
        raise ValueError(f"cannot fail more disks than there are ({fail_n} > {result.disks})")

    n, s = result.disks, result.disk_bytes
    level = _level_of(result)
    f = fail_n

    if level == "0":
        usable = 0 if f >= 1 else n * s
    elif level == "1":
        usable = s if (n - f) >= 1 else 0
    elif level == "5":
        usable = 0 if f >= 2 else (n - 1 - f) * s
    elif level == "6":
        usable = 0 if f >= 3 else (n - 2 - f) * s
    elif level == "10":
        pairs = n // 2
        dead = f // 2                      # worst case: failures concentrated in pairs
        usable = 0 if dead >= pairs else (pairs - dead) * s
    else:
        raise ValueError(f"unsupported RAID level for failure model: {level!r}")

    return {
        "failed_disks": fail_n,
        "survives": fail_n <= result.redundancy,
        "usable_bytes": max(0, usable),
        "usable_bytes_human": humanize(max(0, usable)),
        "lost_bytes": fail_n * s,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="raidcalc",
        description="Estimate RAW and usable capacity of a RAID array.",
        epilog="size + count form: plain ('2.4TB 6') or with an x ('2.4TB x6'). "
                "Examples: raidcalc 2.4TB 6 --raid 5 | raidcalc 8TB 12 --raid 6 --spares 2",
    )
    p.add_argument("size", help="size of a single disk, e.g. 2.4TB, 100GB, 512MiB")
    p.add_argument("count", help="number of such disks — a plain integer (6) or x-form (x6, 6x)", nargs="?")
    p.add_argument("--raid", "-r", default="5", help="RAID level: 0, 1, 5, 6, 10 (default: 5)")
    p.add_argument("--spares", type=int, default=0,
                   help="number of hot spares (reserved, NOT counted in usable capacity)")
    p.add_argument("--fail", type=int, default=0, metavar="N",
                   help="model N failed disks: does the array survive, and at what (degraded) capacity?")
    p.add_argument("--json", action="store_true", help="emit JSON instead of a text report")
    # Allow "2.4TB x6" style: size first. But also support "6x2.4TB"? No—keep size-first, count via arg or --disks.
    p.add_argument("--disks", type=int, default=None,
                   help="(alternative) number of disks; if neither 'count' nor --disks given, defaults to count=disks is inferred from the xN form")
    return p


def _split_xn_count(raw: str):
    """Read the disk count out of the second positional argument.

    Accepts plain ``6`` as well as ``x6`` / ``6x`` / ``x 6`` (the natural
    "2.4TB x 6" way of writing it). Returns ``None`` if it isn't a count, in
    which case the caller errors out with a helpful message.
    """
    if raw is None:
        return None
    s = str(raw).strip().lower()
    if s.startswith("x"):
        s = s[1:].strip()
    if s.endswith("x"):
        s = s[:-1].strip()
    if s.startswith("x"):
        s = s[1:].strip()
    if re.fullmatch(r"\d+", s):
        return int(s)
    return None


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    # Determine disk count: prefer explicit second positional (integer), else --disks.
    count = _split_xn_count(args.count)
    if count is None and args.disks is not None:
        count = args.disks
    if count is None:
        parser.print_usage(sys.stderr)
        print(
            "error: expected a disk count as the second argument (e.g. `6`) or pass --disks 6",
            file=sys.stderr,
        )
        return 2

    try:
        disk_bytes = parse_size(args.size)
        result = calculate(disk_bytes, count, args.raid)
        failure = degraded(result, args.fail) if args.fail > 0 else None
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.spares < 0:
        print("error: --spares must be >= 0", file=sys.stderr)
        return 1

    if args.json:
        payload = asdict(result)
        payload["spares"] = args.spares
        payload["spare_bytes"] = args.spares * disk_bytes
        payload["usable_bytes_human"] = humanize(result.usable_bytes)
        payload["raw_bytes_human"] = humanize(result.raw_bytes)
        if failure is not None:
            payload["failure"] = failure
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0

    print(f"RAID level : {result.raid}")
    print(f"Disks      : {result.disks} x {humanize(result.disk_bytes)}  (min {result.min_disks} for {result.raid})")
    print(f"Raw capacity   : {humanize(result.raw_bytes)}  ({result.raw_bytes} bytes)")
    print(f"Usable capacity: {humanize(result.usable_bytes)}  ({result.usable_bytes} bytes)")
    print(f"Efficiency     : {result.efficiency:.1%} of raw")
    if result.redundancy > 0:
        print(f"Redundancy     : survives up to {result.redundancy} simultaneous disk failure(s)")
    else:
        print("Redundancy     : none — a single disk failure loses the whole array!")
    if args.spares:
        print(f"Hot spares     : {args.spares} (reserved, excluded from usable capacity)")
    if failure is not None:
        print("-" * 50)
        if failure["survives"]:
            tag = f"survives {failure['failed_disks']} failed disk(s) — data still recoverable"
        else:
            tag = f"does NOT survive {failure['failed_disks']} failed disk(s) — DATA LOSS"
        print(f"Failure test : {tag}")
        print(f"             degraded usable: {failure['usable_bytes_human']}   (loses {humanize(failure['lost_bytes'])} vs. full)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
