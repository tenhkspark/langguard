#!/usr/bin/env bash
# Qwen4 パックの自己検査。ネットワーク不要。exit 0 = OK。
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
PROFILE="$HERE/profile.conf"
FIX="$HERE/fixtures/cases.json"

fail=0
say() { printf '%-28s %s\n' "$1" "$2"; }
chk() { if [ "$1" -eq 0 ]; then say "$2" "OK"; else say "$2" "NG"; fail=1; fi; }

[ -f "$PROFILE" ]; chk $? "profile.conf"
[ -f "$FIX" ]; chk $? "fixtures/cases.json"

# 語数と fail_hits
python3 - "$PROFILE" <<'PY'
import sys
lines = [l.split("#", 1)[0].split() for l in open(sys.argv[1], encoding="utf-8")]
words = [p[1] for p in lines if len(p) >= 2 and p[0] == "word"]
fh = [int(p[1]) for p in lines if len(p) >= 2 and p[0] == "fail_hits"]
ok = 1 <= len(words) <= 15 and fh == [1]
print(f"words={len(words)} fail_hits={fh}")
sys.exit(0 if ok else 1)
PY
chk $? "語数(1..15) と fail_hits=1"

# ケース判定（プロファイルあり）と、プロファイルなしの1字が WARN のままであること
python3 - "$ROOT" "$PROFILE" "$FIX" <<'PY'
import json, os, sys
root, profile, fix = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, root)
os.environ["LANGGUARD_PROFILE"] = profile
os.environ.pop("LANGGUARD_FAIL_HITS", None)
import langguard
cases = json.load(open(fix, encoding="utf-8"))
bad = 0
for c in cases:
    rep = langguard.check(c["text"])
    ok = rep.verdict == c["expect"]
    bad += 0 if ok else 1
    print(f'{c["name"]:22s} {rep.verdict:4s} expect={c["expect"]:4s} {"OK" if ok else "NG"}')
os.environ.pop("LANGGUARD_PROFILE", None)
single = next(c["text"] for c in cases if c["name"] == "one_simplified_char")
rep = langguard.check(single, use_profile=False)
ok = rep.verdict == "WARN"
bad += 0 if ok else 1
print(f'{"no-profile single":22s} {rep.verdict:4s} expect=WARN  {"OK" if ok else "NG"}')
sys.exit(0 if bad == 0 else 1)
PY
chk $? "ケース判定"

echo
if [ "$fail" -eq 0 ]; then echo "QWEN4 PACK OK"; else echo "QWEN4 PACK NG"; fi
exit "$fail"
