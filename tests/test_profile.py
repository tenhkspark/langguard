"""環境プロファイルと tune の試験。

    python3 -m unittest discover -s tests -v
"""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import langguard  # noqa: E402
from langguard import check, tune, load_profile  # noqa: E402


class ProfileDedupTest(unittest.TestCase):
    def test_same_word_is_not_written_twice(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.txt")
            os.environ["LANGGUARD_PROFILE"] = path
            try:
                langguard.append_profile("word", ["报告"])
                langguard.append_profile("word", ["报告"])
                langguard.append_profile("word", ["报告", "问题"])
            finally:
                os.environ.pop("LANGGUARD_PROFILE", None)
            lines = [l.strip() for l in open(path, encoding="utf-8") if l.strip()]
            self.assertEqual(lines.count("word 报告"), 1)
            self.assertIn("word 问题", lines)


class ProfileTest(unittest.TestCase):
    def test_extra_word_makes_it_fail(self):
        text = "この文には报告が入っています。日本語の文が続きます。"
        before = check(text, use_profile=False)
        after = check(text, extra_words=("报告",), use_profile=False)
        self.assertLess(before.weight, after.weight)
        self.assertEqual(after.verdict, "FAIL", after.summary())

    def test_allow_word_suppresses(self):
        text = "日本語の文です。我们という語を引用したい。ここは日本語として通す。"
        strict = check(text, use_profile=False)
        relaxed = check(text, allow_words=("我们",), use_profile=False)
        self.assertGreater(strict.weight, relaxed.weight)

    def test_allow_char_removes_from_table(self):
        text = "この字は日本語でも使う：这"
        before = check(text, use_profile=False)
        after = check(text, allow_chars=("这",), use_profile=False)
        self.assertEqual(before.weight, 1, before.summary())
        self.assertEqual(after.weight, 0, after.summary())

    def test_profile_file_roundtrip(self):
        fd, path = tempfile.mkstemp(suffix=".txt")
        os.close(fd)
        with open(path, "w", encoding="utf-8") as f:
            f.write("word 报告\nallow 我们\nchar 这\n")
        prof = load_profile(path)
        self.assertEqual(prof["words"], ["报告"])
        self.assertEqual(prof["allow"], ["我们"])
        self.assertEqual(prof["chars"], ["这"])
        os.unlink(path)

    def test_tune_proposes_candidate(self):
        samples = ["我们在网关的入口处限制语言，这个报告很重要。",
                   "请把这个报告发给我，我们下周再看。"]
        r = tune(samples)
        grams = [g for g, _ in r["candidates"]]
        self.assertTrue(any("报告" in g or g == "报告" for g in grams), grams[:10])
        self.assertEqual(r["samples"], 2)


class CliProfileTest(unittest.TestCase):
    def test_add_word_then_check_with_profile(self):
        fd, path = tempfile.mkstemp(suffix=".txt")
        os.close(fd)
        try:
            r = subprocess.run([sys.executable, os.path.join(HERE, "langguard.py"),
                                "profile", "add-word", "报告", "--path", path],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(path, encoding="utf-8") as f:
                self.assertIn("报告", f.read())
            r2 = subprocess.run([sys.executable, os.path.join(HERE, "langguard.py"), "text",
                                 "この文には报告が入っています。日本語が続きます。", "--profile", path],
                                capture_output=True, text=True)
            self.assertEqual(r2.returncode, 1, r2.stdout)   # 追加語で不合格
        finally:
            if os.path.exists(path):
                os.unlink(path)


if __name__ == "__main__":
    unittest.main()
