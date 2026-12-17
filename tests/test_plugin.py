"""Hermes 出口プラグインの試験（ネットワーク不要・校正は差し替える）。

    python3 -m unittest discover -s tests -v
"""
import importlib.util
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

PLUGIN = os.path.join(HERE, "hermes_plugin", "__init__.py")
spec = importlib.util.spec_from_file_location("langguard_hermes_plugin", PLUGIN)
assert spec is not None and spec.loader is not None
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


def _fix(s: str, model: str = "") -> str:
    """校正の代役: よく出る中国語の語だけ置き換える（長さはほぼ同じ）。"""
    return (s.replace("也不是", "でもなければ")
             .replace("我们", "わたしたち")
             .replace("这个问题", "この問題"))


class PluginTest(unittest.TestCase):
    def setUp(self):
        self._orig_repair = plugin._repair
        self._orig_line = plugin._repair_line
        plugin._repair = _fix
        plugin._repair_line = _fix

    def tearDown(self):
        plugin._repair = self._orig_repair
        plugin._repair_line = self._orig_line

    # --- 全体を直す経路（短い・コード少ない） ---
    def test_clean_text_untouched(self):
        clean = "日本語の文です。中国語はありません。" * 3
        self.assertIsNone(plugin.transform_llm_output(response_text=clean, session_id="t"))

    def test_short_contamination_is_fixed(self):
        bad = "手に入ったのは模型です。PHOTONそのもの也不是、ましてPhotonInferではありません。"
        out = plugin.transform_llm_output(response_text=bad, session_id="t")
        self.assertIsNotNone(out)
        self.assertIn("でもなければ", out)
        self.assertNotIn("也不是", out)

    def test_bad_length_ratio_is_rejected(self):
        plugin._repair = lambda text, model="": "短い。"  # 要約事故を模す
        plugin._repair_line = lambda s, model="": None
        bad = "手に入ったのは模型です。PHOTONそのもの也不是、ましてPhotonInferではありません。"
        self.assertIsNone(plugin.transform_llm_output(response_text=bad, session_id="t"))

    def test_short_summary_full_repair_falls_back_to_lines(self):
        plugin._repair = lambda text, model="": "短い。"
        bad = "模型です。そのもの也不是、ましてではありません。"
        out = plugin.transform_llm_output(response_text=bad, session_id="t")
        self.assertIsNotNone(out)
        self.assertNotIn("也不是", out)

    def test_partial_full_repair_falls_back_to_lines(self):
        plugin._repair = lambda text, model="": text  # 直しきれない
        bad = "模型です。そのもの也不是、ましてではありません。"
        out = plugin.transform_llm_output(response_text=bad, session_id="t")
        self.assertIsNotNone(out)
        self.assertNotIn("也不是", out)

    def test_line_failure_retries_full_repair(self):
        calls = {"n": 0}

        def repair(text, model=""):
            calls["n"] += 1
            return text if calls["n"] == 1 else _fix(text)

        plugin._repair = repair
        plugin._repair_line = lambda s, model="": None
        bad = "模型です。そのもの也不是、ましてではありません。"
        out = plugin.transform_llm_output(response_text=bad, session_id="t")
        self.assertIsNotNone(out)
        self.assertNotIn("也不是", out)
        self.assertEqual(calls["n"], 2)

    def test_repair_model_keeps_valid_turn_model(self):
        orig = plugin._model_ids
        old = os.environ.pop("LANGGUARD_REPAIR_MODEL", None)
        plugin._model_ids = lambda base: ["qwen4-35b-a3b", "chat-api"]
        try:
            self.assertEqual(
                plugin._resolve_repair_model("http://127.0.0.1:4000/v1", "qwen4-35b-a3b"),
                "qwen4-35b-a3b")
        finally:
            plugin._model_ids = orig
            if old is not None:
                os.environ["LANGGUARD_REPAIR_MODEL"] = old

    def test_repair_model_falls_back_when_turn_model_unknown(self):
        orig = plugin._model_ids
        old = os.environ.pop("LANGGUARD_REPAIR_MODEL", None)
        plugin._model_ids = lambda base: ["chat-api", "qwen4-35b-a3b"]
        try:
            self.assertEqual(
                plugin._resolve_repair_model("http://127.0.0.1:4000/v1", "deepseek-flash"),
                "chat-api")
        finally:
            plugin._model_ids = orig
            if old is not None:
                os.environ["LANGGUARD_REPAIR_MODEL"] = old

    def test_repair_failure_keeps_original(self):
        plugin._repair = lambda text, model="": None
        plugin._repair_line = lambda s, model="": None
        bad = "模型です。そのもの也不是、ましてではありません。"
        self.assertIsNone(plugin.transform_llm_output(response_text=bad, session_id="t"))

    def test_mostly_chinese_reply_is_skipped(self):
        zh = "我们在网关的入口处限制语言，这是最重要的。只能说日语，不准用中文的助词。" * 3
        self.assertIsNone(plugin.transform_llm_output(response_text=zh, session_id="t"))

    def test_long_pure_chinese_fail_is_repaired(self):
        # 2026-12-17: kana 0 / cjk 60 の FAIL（実例 13:54「好——trap 又正确地把…」）は
        # 長い純中国語なので直す側に回す（apollon 裁定: cjk>=30 の FAIL は skip しない）
        zh = "好——trap 又正确地把状态恢复回去了。但远程脚本里的一步会先检查这个目录，结果写错了。" * 4
        calls = []
        plugin._repair = lambda s, model="": (calls.append(s), s.replace("错", "まる"))[1]
        plugin._repair_line = lambda s, model="": (calls.append(s), s.replace("错", "まる"))[1]
        plugin.transform_llm_output(response_text=zh, session_id="t")
        self.assertGreater(len(calls), 0, "cjk>=30 の FAIL は skip されず repair に回るべき")

    # --- 行単位の経路（長い・コード混じり） ---
    def test_long_text_fixes_only_bad_line(self):
        good = "日本語の行です。" * 300
        bad = "この行に 也不是 が混ざっています。"
        text = good + "\n" + bad + "\n" + "末尾の行です。"
        out = plugin.transform_llm_output(response_text=text, session_id="t")
        self.assertIsNotNone(out)
        self.assertIn("でもなければ", out)
        self.assertNotIn("也不是", out)
        self.assertEqual(len(out.split("\n")), len(text.split("\n")))
        self.assertTrue(out.startswith(good))

    def test_code_fence_lines_are_not_touched(self):
        text = ("説明の行です。\n"
                "```python\n"
                "x = '也不是'\n"
                "```\n"
                "本文の行に 也不是 が入っています。\n") + "日本語の行です。" * 200
        out = plugin.transform_llm_output(response_text=text, session_id="t")
        self.assertIsNotNone(out)
        self.assertIn("x = '也不是'", out)          # フェンス内は原文のまま
        self.assertIn("でもなければ", out)

    def test_line_limit(self):
        bad_lines = "\n".join(f"行{i}: 也不是 が混ざっています。" for i in range(12))
        text = bad_lines + "\n" + "日本語の行です。" * 200
        out = plugin.transform_llm_output(response_text=text, session_id="t")
        self.assertIsNotNone(out)
        fixed_count = out.count("でもなければ")
        self.assertLessEqual(fixed_count, plugin.MAX_REPAIR_LINES)
        self.assertGreaterEqual(fixed_count, 1)

    def test_line_repair_rejects_bad_length(self):
        plugin._repair_line = lambda s, model="": "短"
        text = "本文に 也不是 が入っています。\n" + "日本語の行です。" * 400
        self.assertIsNone(plugin.transform_llm_output(response_text=text, session_id="t"))


if __name__ == "__main__":
    unittest.main()
