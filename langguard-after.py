#!/usr/bin/env python3
"""langguard の after 計測: state.db の直近 assistant 本文を check して PASS/FAIL/WARN を数える。

- LLM 呼び出しゼロ（langguard.check は字表と語の照合だけ）
- 対象: 3席の state.db の assistant 本文（直近 --hours 時間、既定 24）
- 出力: 1行「OK/NG  langguard after: n=... PASS=... FAIL=... WARN=... rate=0.0% (since ...)」
- NG 条件: FAIL 率 > --thresh（既定 2.0%）。daily-health の NG 行に乗る。
- ログ: ops/logs/langguard-after.tsv（1行: date, n, pass, fail, warn, fail_rate）
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

LEG = Path(__file__).resolve().parents[2] / "tools/langguard/langguard.py"
HOMES = {
    "default": Path.home() / ".hermes/state.db",
    "apollon": Path.home() / ".hermes/profiles/apollon/state.db",
    "daedalus": Path.home() / ".hermes/profiles/daedalus/state.db",
}
TSV = Path(__file__).resolve().parents[1] / "logs/langguard-after.tsv"


def _check(text: str) -> str:
    """Return verdict for one text ('PASS'/'WARN'/'FAIL'/'ERR')."""
    try:
        r = subprocess.run([sys.executable, str(LEG), "text", text, "--json"],
                           capture_output=True, text=True, timeout=30)
        j = json.loads(r.stdout)
        v = j.get("verdict")
        if v is None and isinstance(j, dict) and j:
            v = next(iter(j.values())).get("verdict")
        return str(v or "ERR")
    except Exception:
        return "ERR"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--thresh", type=float, default=2.0, help="FAIL rate %% to alert")
    ap.add_argument("--no-tsv", action="store_true")
    a = ap.parse_args()

    since = time.time() - a.hours * 3600
    counts = {"PASS": 0, "WARN": 0, "FAIL": 0, "ERR": 0}
    n = 0
    for seat, db in HOMES.items():
        if not db.exists():
            continue
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            rows = list(con.execute(
                "select content from messages where role='assistant' and content is not null and content != '' "
                "and timestamp >= ?", (since,)))
            con.close()
        except Exception:
            continue
        for (c,) in rows:
            v = _check(str(c))
            counts[v] = counts.get(v, 0) + 1
            n += 1

    fail = counts["FAIL"]
    rate = (fail / n * 100) if n else 0.0
    since_s = dt.datetime.fromtimestamp(since).strftime("%m-%d %H:%M")
    line = (f"langguard after: n={n} PASS={counts['PASS']} FAIL={fail} WARN={counts['WARN']} "
            f"rate={rate:.1f}% (since {since_s}, {a.hours}h)")
    verdict = "NG" if (n >= 20 and rate > a.thresh) else "OK"
    print(f"{verdict:<4} {line}")

    if not a.no_tsv:
        TSV.parent.mkdir(parents=True, exist_ok=True)
        new = not TSV.exists() or TSV.stat().st_size == 0
        with TSV.open("a", encoding="utf-8") as fh:
            if new:
                fh.write("date\tn\tpass\tfail\twarn\tfail_rate\n")
            fh.write(f"{dt.date.today().isoformat()}\t{n}\t{counts['PASS']}\t{fail}\t{counts['WARN']}\t{rate:.2f}\n")
    return 1 if verdict == "NG" else 0


if __name__ == "__main__":
    sys.exit(main())
