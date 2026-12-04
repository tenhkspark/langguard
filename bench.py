"""使っている時の速度を測る（langguard）。

用途: 変更前後で「1ターンの邪魔にならない」ことを数字で確かめる。
CLI: python3 bench.py [--json] [--assert]

--assert を付けると、下の LIMITS を超えた時に終了コード1を返す（CI の回帰防止）。
限界値は「この機械で実測した値の5〜20倍」に置いてある。遅いCIでも誤爆させないため。
"""
import argparse
import importlib.util
import json
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from langguard import check  # noqa: E402

BASE = ("今日は東京都内で会議がありました。資料は昨日の夜に作ったもので、"
        "参加者は十人ほどです。議論は三つの論点に分かれ、最後に次回の日程を決めました。")

# 回帰防止の限界（ミリ秒）。実測値の5〜20倍。ここを超えたら「遅くなった」とみなす。
LIMITS = {
    "check_660": 5.0,
    "check_5000": 20.0,
    "check_20000": 60.0,
    "check_60000": 150.0,
    "plugin_clean_8000": 200.0,
}


def _text(n: int) -> str:
    return (BASE * ((n // len(BASE)) + 2))[:n]


def _median_ms(fn, repeat=15) -> float:
    ts = []
    for _ in range(repeat):
        t0 = time.perf_counter()
        fn()
        ts.append((time.perf_counter() - t0) * 1000)
    return round(statistics.median(ts), 2)


def run() -> dict:
    out = {}
    for n in (660, 5000, 20000, 60000):
        t = _text(n)
        out[f"check_{n}"] = _median_ms(lambda t=t: check(t))
    # 出口プラグイン: 清浄な長文（触らない経路）の所要
    try:
        spec = importlib.util.spec_from_file_location("lgp", os.path.join(HERE, "hermes_plugin", "__init__.py"))
        if spec is None or spec.loader is None:
            raise RuntimeError("hermes_plugin が見つかりません")
        plug = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(plug)
        clean = _text(8000)
        out["plugin_clean_8000"] = _median_ms(
            lambda: plug.transform_llm_output(response_text=clean, session_id="bench"), repeat=9)
    except Exception as e:  # プラグインが無い環境でも他は測る
        out["plugin_clean_8000"] = None
        out["plugin_error"] = f"{type(e).__name__}: {e}"
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="langguard の速度を測る")
    ap.add_argument("--json", action="store_true", help="JSONで出す")
    ap.add_argument("--assert", dest="assert_", action="store_true", help="限界を超えたら終了コード1")
    a = ap.parse_args(argv)
    r = run()
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        for k, v in r.items():
            if v is None:
                print(f"  {k}: n/a")
            elif isinstance(v, (int, float)):
                print(f"  {k}: {v}ms")
            else:
                print(f"  {k}: {v}")
    if a.assert_:
        bad = [k for k, lim in LIMITS.items() if isinstance(r.get(k), (int, float)) and r[k] > lim]
        if bad:
            print(f"遅くなっています: {bad}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
