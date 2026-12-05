"""CLI の試験（終了コード・雛形・出力）."""
import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
# 試験は利用者のプロファイルを読まない（~/.hermes/langguard-profile.txt に依存しない）
import tempfile  # noqa: E402
os.environ["LANGGUARD_PROFILE"] = os.path.join(tempfile.mkdtemp(prefix="langguard-test-"), "absent.txt")

import subprocess  # noqa: E402

import langguard  # noqa: E402


class CliTest(unittest.TestCase):
    def _run(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = langguard.main(list(argv))
        return rc, buf.getvalue()

    def test_text_pass_exit0(self):
        rc, out = self._run("text", "日本語の文書を日本語のまま保つための道具です。")
        self.assertEqual(rc, 0)
        self.assertIn("合格", out)

    def test_text_fail_exit1(self):
        rc, out = self._run("text", "我们在网关的入口处限制语言，这是最重要的。")
        self.assertEqual(rc, 1)
        self.assertIn("不合格", out)

    def test_prompt_and_table(self):
        rc, out = self._run("prompt")
        self.assertEqual(rc, 0)
        self.assertIn("出力言語: 日本語", out)
        rc, out = self._run("table")
        self.assertIn("字", out)

    def test_snippet_targets(self):
        rc, out = self._run("snippet")
        self.assertEqual(rc, 0)
        for t in ("litellm", "openai", "python", "git-hook", "hermes", "ci", "client"):
            self.assertIn(t, out)
        rc, out = self._run("snippet", "litellm")
        self.assertIn("callbacks", out)
        self.assertIn("langguard_hook.proxy_handler_instance", out)

    def test_check_fail_on_warn(self):
        # 1ヒット=注意。--fail-on warn なら終了コード1になる
        fd, path = tempfile.mkstemp(suffix=".md")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("この問題は単純です。检查だけして返します。\n" + "日本語の文。" * 20)
        try:
            rc, _ = self._run("check", path)
            self.assertEqual(rc, 0)
            rc, _ = self._run("check", path, "--fail-on", "warn")
            self.assertEqual(rc, 1)
        finally:
            os.unlink(path)

    def test_table_file_is_not_scanned(self):
        # 字表そのものを検査対象にしない（自分自身を不合格にしない）
        out = subprocess.run(
            [sys.executable, os.path.join(HERE, "langguard.py"), "check", HERE,
             "--exclude", "samples", "--exclude", "holdout",
             "--exclude", "notes", "--exclude", "qwen4-lab"],
            capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout[-500:])
        self.assertNotIn("simplified_only.txt", out.stdout)

    def test_snippet_runs_as_script(self):
        # 単体実行（python3 langguard.py snippet）でも snippets.py が見つかる
        out = subprocess.run(
            [sys.executable, os.path.join(HERE, "langguard.py"), "snippet", "git-hook"],
            capture_output=True, text=True, cwd="/")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("pre-commit", out.stdout)


if __name__ == "__main__":
    unittest.main()

class OptionWiringTest(unittest.TestCase):
    """オプションが判定に届いていること（レビューで見つかった配線切れの再発防止）。"""

    def _run(self, *argv):
        buf, err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            rc = langguard.main(list(argv))
        return rc, buf.getvalue(), err.getvalue()

    def test_fail_hits_raises_the_bar(self):
        text = "この文には简单な字が4つあります。"
        low = self._run("text", text, "--fail-hits", "100")
        self.assertEqual(low[0], 0, low[1])          # 閾値を上げれば通る
        self.assertIn("注意", low[1])
        high = self._run("text", text, "--fail-hits", "1")
        self.assertEqual(high[0], 1, high[1])

    def test_no_profile_ignores_default_profile(self):
        with tempfile.TemporaryDirectory() as d:
            prof = os.path.join(d, "p.txt")
            with open(prof, "w", encoding="utf-8") as f:
                f.write("word 报告\n")
            old = os.environ.get("LANGGUARD_PROFILE")
            os.environ["LANGGUARD_PROFILE"] = prof
            try:
                on = self._run("text", "この文には报告が入っています。")
                off = self._run("text", "この文には报告が入っています。", "--no-profile")
            finally:
                if old is None:
                    os.environ.pop("LANGGUARD_PROFILE", None)
                else:
                    os.environ["LANGGUARD_PROFILE"] = old
            self.assertEqual(on[0], 1, on[1])        # 語で不合格
            self.assertEqual(off[0], 0, off[1])      # プロファイル無効（簡体字1字＝注意）

    def test_exclude_skips_samples(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "samples"))
            with open(os.path.join(d, "clean.md"), "w", encoding="utf-8") as f:
                f.write("日本語の文書です。")
            with open(os.path.join(d, "samples", "bad.md"), "w", encoding="utf-8") as f:
                f.write("この文には问题が入っています。")
            rc_all, out_all, _ = self._run("check", d, "--quiet")
            rc_ex, out_ex, _ = self._run("check", d, "--quiet", "--exclude", "samples")
            self.assertEqual(rc_all, 1, out_all)          # 見本は不合格
            self.assertEqual(rc_ex, 0, out_ex)            # 外すと合格
            self.assertIn("1本", out_ex)

    def test_calibrate_dry_run_does_not_write(self):
        with tempfile.TemporaryDirectory() as d:
            samp = os.path.join(d, "s.txt")
            prof = os.path.join(d, "p.txt")
            with open(samp, "w", encoding="utf-8") as f:
                f.write("この結論は报告の通りです。\n\n次の报告です。\n")
            rc, out, _err = self._run("calibrate", samp, "--profile", prof)
            self.assertEqual(rc, 0, out)
            self.assertIn("报告", out)
            self.assertFalse(os.path.exists(prof))          # 下見は書かない

    def test_calibrate_apply_measures_before_after(self):
        with tempfile.TemporaryDirectory() as d:
            samp = os.path.join(d, "s.txt")
            prof = os.path.join(d, "p.txt")
            with open(samp, "w", encoding="utf-8") as f:
                f.write("この結論は报告の通りです。\n\n次の报告です。\n")
            rc, out, _err = self._run("calibrate", samp, "--profile", prof, "--apply")
            self.assertEqual(rc, 0, out)
            self.assertIn("前 不合格=0", out)
            self.assertIn("後 不合格=2", out)               # 語を足して合格→不合格
            self.assertTrue(os.path.exists(prof))
            self.assertIn("word 报告", open(prof, encoding="utf-8").read())

    def test_bulk_check_parallel_matches_serial(self):
        # 16本以上は並列、LANGGUARD_NO_POOL=1 は直列。結果（件数）が一致すること
        with tempfile.TemporaryDirectory() as d:
            for i in range(20):
                with open(os.path.join(d, f"f{i}.md"), "w", encoding="utf-8") as f:
                    f.write("日本語の文書です。" if i % 2 else "この文には问题が入っています。")
            old = os.environ.pop("LANGGUARD_NO_POOL", None)
            try:
                par = self._run("check", d, "--quiet")
                os.environ["LANGGUARD_NO_POOL"] = "1"
                ser = self._run("check", d, "--quiet")
            finally:
                os.environ.pop("LANGGUARD_NO_POOL", None)
                if old is not None:
                    os.environ["LANGGUARD_NO_POOL"] = old
            self.assertEqual(par[0], ser[0])
            tail_par = par[1].strip().splitlines()[-1]
            tail_ser = ser[1].strip().splitlines()[-1]
            self.assertEqual(tail_par, tail_ser)

    def test_missing_path_is_usage_error(self):
        rc, out, err = self._run("check", "/no/such/file.md")
        self.assertEqual(rc, 2, out)
        self.assertIn("ありませんでした", err)


if __name__ == "__main__":
    unittest.main()
