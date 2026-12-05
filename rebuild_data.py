#!/usr/bin/env python3
"""data/simplified_only.txt を作り直す（保守用）。

流れ:
  1. OpenCC の STCharacters.txt（簡体→繁体）を取り、簡体形が繁体と違う BMP の字だけ残す
     → 日本語の新字体（変・実・圧 など）は OpenCC 側に無いので混ざらない
  2. 常用漢字 2136 字を落とす（学・体・国・会 など日中共通の字）
  3. JA_EXCEPTIONS（日本語でも使う常用外の字）を落とす
  4. data/simplified_only.txt に書き出し、単体試験を走らせる

ネットワークが要る（OpenCC raw / jouyou 一覧）。常用漢字の差分が出たら JA_EXCEPTIONS を見直す。

    python3 rebuild_data.py（clone のルートで）
"""
import ast
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data", "simplified_only.txt")

ST_URL = "https://raw.githubusercontent.com/BYVoid/OpenCC/master/data/dictionary/STCharacters.txt"
JOYO_URL = "https://raw.githubusercontent.com/nicknickovich/jouyou-kanji-list/master/kanji.py"

# 簡体形だが日本語でも使う字（常用漢字の外）。誤検出の元なので根拠付きで持つ。
JA_EXCEPTIONS = {
    "剥": "剥く", "嘘": "嘘", "掴": "掴む", "彦": "彦", "晒": "晒す",
    "遥": "遥か", "洒": "洒落", "凭": "凭れる", "俣": "俣", "厨": "厨房",
}


def fetch(url: str) -> str:
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def main() -> int:
    st = fetch(ST_URL)
    cand = set()
    for line in st.splitlines():
        if not line or line.startswith("#") or "\t" not in line:
            continue
        k, v = line.split("\t", 1)
        if len(k) != 1 or not ("\u4e00" <= k <= "\u9fff"):
            continue
        if k in v.split():
            continue                    # 面→面 麵 のような双方向は除く
        cand.add(k)

    kj = fetch(JOYO_URL)
    m = re.search(r"kanji_list\s*=\s*", kj)
    if not m:
        print("jouyou list not found in fetched source", file=sys.stderr)
        return 2
    joyo = {d["New"] for d in ast.literal_eval(kj[m.end():].strip()) if d.get("New")}

    final = sorted(cand - joyo - set(JA_EXCEPTIONS))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("# langguard: 日本語の表記で使わない簡体字（1行1字）\n")
        f.write("# 出所: OpenCC STCharacters.txt（Apache-2.0, https://github.com/BYVoid/OpenCC）から導出。\n")
        f.write("#   簡体形が繁体形と異なる BMP の字を抽出し、常用漢字2136字と、日本語でも使う常用外字\n")
        f.write("#   （" + " ".join(sorted(JA_EXCEPTIONS)) + "）を除いた。帰属は NOTICE.md。\n")
        f.write("# 作り直すには: python3 rebuild_data.py\n")
        for c in final:
            f.write(c + "\n")
    print(f"wrote {len(final)} chars -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
