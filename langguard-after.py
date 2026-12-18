#!/usr/bin/env python3
"""langguard の after 計測: state.db の直近 assistant 本文を check して PASS/FAIL/WARN を数える。

- LLM 呼び出しゼロ（langguard.check は字表と語の照合だけ）
- 対象: 各席の state.db の assistant 本文（直近 --hours 時間、既定 24）
- 出力: 1行「OK/NG  langguard after: n=... PASS=... FAIL=... WARN=... rate=0.0% (since ...)」
- NG 条件: FAIL 率 > --thresh（既定 2.0%）。daily-health の NG 行に乗る。
- 累積ログ: --out か環境変数 LANGGUARD_AFTER_OUT を渡したときだけ追記（既定は stdout のみ）。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

LEG = Path(__file__).resolve().parents[2] / "tools/langguard/langguard.py"
_HOME = Path.home()
HOMES = {
    "default": _HOME / ".hermes/state.db",
    "apollon": _HOME / ".hermes/profiles/apollon/state.db",
    "daedalus": _HOME / ".hermes/profiles/daedalus/state.db",
}


def _check_json(text: str) -> dict:
    """Return the parsed JSON from langguard, or {} on failure."""
    try:
        r = subprocess.run([sys.executable, str(LEG), "text", text, "--json"],
                           capture_output=True, text=True, timeout=60)
        j = json.loads(r.stdout)
        return j if isinstance(j, dict) else {}
    except Exception:
        return {}


def _check(text: str) -> str:
    """Return verdict for one text ('PASS'/'WARN'/'FAIL'/'ERR')."""
    j = _check_json(text)
    v = j.get("verdict")
    if v is None and j:
        v = next(iter(j.values())).get("verdict")
    return str(v or "ERR")


def _summaries(homes: dict, since: float) -> tuple[int, int]:
    """Compaction summaries only: (n, simplified_total).

    The summary series is separate from the main FAIL rate on purpose: a summary
    legitimately quotes the profile word list (10 words), which would show up as
    FAIL words with 0 simplified glyphs. The C (compression aux thinking on)
    trigger is simplified > 0, so only simplified and n are recorded here.
    """
    n = 0
    simplified = 0
    for _seat, db in homes.items():
        if not db.exists():
            continue
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            rows = list(con.execute(
                "select content from messages where role='assistant' and content is not null "
                "and content like '%COMPACTION SUMMARY BELOW%' and timestamp >= ?", (since,)))
            con.close()
        except Exception:
            continue
        for (c,) in rows:
            j = _check_json(str(c))
            if not j:
                continue
            n += 1
            simplified += len(j.get("simplified") or [])
    return n, simplified


def _summaries_lines(homes: dict, since: float) -> list[str]:
    """One 'YYYY-MM-DDTHH:MM  simplified=N' line per compaction summary in the window."""
    out = []
    for _seat, db in homes.items():
        if not db.exists():
            continue
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            rows = list(con.execute(
                "select timestamp, content from messages where role='assistant' and content is not null "
                "and content like '%COMPACTION SUMMARY BELOW%' and timestamp >= ? order by timestamp", (since,)))
            con.close()
        except Exception:
            continue
        for ts, c in rows:
            j = _check_json(str(c))
            if not j:
                continue
            out.append("%s\tsimplified=%d\tn=%d" % (
                dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M"), len(j.get("simplified") or []), 1))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--thresh", type=float, default=2.0, help="FAIL rate %% to alert")
    ap.add_argument("--no-tsv", action="store_true")
    ap.add_argument("--out", default=os.environ.get("LANGGUARD_AFTER_OUT"),
                    help="append one TSV line per run to this file (default: none)")
    ap.add_argument("--db", action="append", default=[],
                    help="seat=path of a state.db to scan (repeatable; replaces defaults)")
    ap.add_argument("--summaries", action="store_true",
                    help="also report compaction summaries: n and simplified glyphs only "
                         "(separate series; does NOT change the main FAIL rate)")
    ap.add_argument("--summaries-out", default=None,
                    help="append one line per compaction summary (date, simplified, n) to this file")
    ap.add_argument("--split", action="store_true",
                    help="also report FAIL rate split into final (no tool_calls) and commentary "
                         "(tool_calls present; the exit plugin never checks these). Measurement only.")
    a = ap.parse_args()

    homes = dict(HOMES)
    if a.db:
        homes = {}
        for item in a.db:
            seat, _, path = item.partition("=")
            homes[seat or "default"] = Path(path).expanduser()
    out = Path(a.out).expanduser() if a.out else None
    if a.no_tsv:
        out = None

    since = time.time() - a.hours * 3600
    counts = {"PASS": 0, "WARN": 0, "FAIL": 0, "ERR": 0}
    split = {"final": {"PASS": 0, "WARN": 0, "FAIL": 0, "ERR": 0},
             "commentary": {"PASS": 0, "WARN": 0, "FAIL": 0, "ERR": 0}}
    n = 0
    for seat, db in homes.items():
        if not db.exists():
            continue
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            rows = list(con.execute(
                "select content, tool_calls from messages where role='assistant' and content is not null "
                "and content != '' and timestamp >= ?", (since,)))
            con.close()
        except Exception:
            continue
        for c, tc in rows:
            v = _check(str(c))
            counts[v] = counts.get(v, 0) + 1
            n += 1
            has_tc = tc is not None and str(tc).strip() not in ("", "[]", "null", "None")
            split["commentary" if has_tc else "final"][v] += 1

    fail = counts["FAIL"]
    rate = (fail / n * 100) if n else 0.0
    since_s = dt.datetime.fromtimestamp(since).strftime("%m-%d %H:%M")
    line = (f"langguard after: n={n} PASS={counts['PASS']} FAIL={fail} WARN={counts['WARN']} "
            f"rate={rate:.1f}% (since {since_s}, {a.hours}h)")
    verdict = "NG" if (n >= 20 and rate > a.thresh) else "OK"
    print(f"{verdict:<4} {line}")

    if a.split:
        for kind in ("final", "commentary"):
            k = split[kind]
            kn = k["PASS"] + k["WARN"] + k["FAIL"] + k["ERR"]
            kr = (k["FAIL"] / kn * 100) if kn else 0.0
            print(f"  {kind}: n={kn} PASS={k['PASS']} FAIL={k['FAIL']} WARN={k['WARN']} rate={kr:.1f}%")

    if a.summaries:
        sn, ss = _summaries(homes, since)
        print(f"summaries: n={sn} simplified={ss} (separate series; not in the FAIL rate)")
        if a.summaries_out:
            sout = Path(a.summaries_out).expanduser()
            sout.parent.mkdir(parents=True, exist_ok=True)
            with sout.open("a", encoding="utf-8") as fh:
                for ln in _summaries_lines(homes, since):
                    fh.write(ln + "\n")

    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        new = not out.exists() or out.stat().st_size == 0
        with out.open("a", encoding="utf-8") as fh:
            if new:
                fh.write("date\tn\tpass\tfail\twarn\tfail_rate\n")
            fh.write(f"{dt.date.today().isoformat()}\t{n}\t{counts['PASS']}\t{fail}\t{counts['WARN']}\t{rate:.2f}\n")
    return 1 if verdict == "NG" else 0


if __name__ == "__main__":
    sys.exit(main())
