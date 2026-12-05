"""Qwen4 専用プロファイルの回帰試験。

qwen4/profile.conf の各語が、Qwen4 の混じり文を FAIL にし、
清浄な日本語を壊さないことを確かめる。厳しさは LANGGUARD_FAIL_HITS=1
（Qwen4 の推奨設定。1字の簡体字も FAIL にする）。
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.environ.setdefault("LANGGUARD_PROFILE", os.path.join(HERE, "qwen4", "profile.conf"))

from langguard import check  # noqa: E402

PROFILE = os.path.join(HERE, "qwen4", "profile.conf")
CASES = os.path.join(HERE, "qwen4", "fixtures", "cases.json")


class Qwen4ProfileTest(unittest.TestCase):
    def setUp(self):
        self._old = {k: os.environ.get(k) for k in ("LANGGUARD_PROFILE", "LANGGUARD_FAIL_HITS")}
        os.environ["LANGGUARD_PROFILE"] = PROFILE
        os.environ["LANGGUARD_FAIL_HITS"] = "1"

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_profile_exists_and_not_empty(self):
        self.assertTrue(os.path.exists(PROFILE))
        words = [l.split()[1] for l in open(PROFILE, encoding="utf-8")
                 if l.split() and l.split()[0] == "word"]
        self.assertGreaterEqual(len(words), 1)
        self.assertLessEqual(len(words), 15)

    def test_each_word_fails(self):
        words = [l.split()[1] for l in open(PROFILE, encoding="utf-8")
                 if l.split() and l.split()[0] == "word"]
        for w in words:
            r = check("この文には" + w + "が入っています。")
            self.assertEqual(r.verdict, "FAIL", w)

    def test_clean_japanese_still_passes(self):
        r = check("今日は会議がありました。資料は昨日作りました。")
        self.assertEqual(r.verdict, "PASS")

    def test_fail_hits_directive_without_env(self):
        # プロファイルの fail_hits 1 だけで strict になる（環境変数なし）
        os.environ.pop("LANGGUARD_FAIL_HITS", None)
        r = check("この文は检查だけです。")
        self.assertEqual(r.verdict, "FAIL")

    def test_pack_cases(self):
        # 配布パックの固定ケース（qwen4/fixtures/cases.json）が期待どおり
        for c in json.load(open(CASES, encoding="utf-8")):
            self.assertEqual(check(c["text"]).verdict, c["expect"], c["name"])


if __name__ == "__main__":
    unittest.main()
