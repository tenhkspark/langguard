"""入口フック（system 行の差し込み）の試験。litellm は要らない。"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from langguard import MARKER, SYSTEM_LINE, inject_language_line, wants_injection  # noqa: E402


class InjectTest(unittest.TestCase):
    def test_appends_to_existing_system(self):
        data = {"model": "m", "messages": [
            {"role": "system", "content": "You are Hermes."},
            {"role": "user", "content": "こんにちは"},
        ]}
        self.assertTrue(inject_language_line(data))
        self.assertEqual(len(data["messages"]), 2)
        self.assertIn(MARKER, data["messages"][0]["content"])
        self.assertTrue(data["messages"][0]["content"].startswith("You are Hermes."))

    def test_inserts_system_when_absent(self):
        data = {"messages": [{"role": "user", "content": "hello"}]}
        self.assertTrue(inject_language_line(data))
        self.assertEqual(data["messages"][0]["role"], "system")
        self.assertEqual(len(data["messages"]), 2)

    def test_idempotent(self):
        data = {"messages": [{"role": "user", "content": "hello"}]}
        inject_language_line(data)
        snapshot = [dict(m) for m in data["messages"]]
        self.assertFalse(inject_language_line(data))
        self.assertEqual(data["messages"], snapshot)

    def test_multipart_content(self):
        data = {"messages": [{"role": "system", "content": [
            {"type": "text", "text": "You are Hermes."},
            {"type": "image_url", "image_url": {"url": "x"}},
        ]}, {"role": "user", "content": "hi"}]}
        self.assertTrue(inject_language_line(data))
        parts = data["messages"][0]["content"]
        self.assertEqual(parts[-1]["type"], "text")
        self.assertIn(MARKER, parts[-1]["text"])

    def test_tail_line_appended_last(self):
        data = {"messages": [{"role": "system", "content": "You are X."},
                             {"role": "user", "content": "hi"}]}
        self.assertTrue(inject_language_line(data, tail="出力言語: 日本語。"))
        self.assertEqual(data["messages"][-1], {"role": "system", "content": "出力言語: 日本語。"})
        self.assertEqual(len(data["messages"]), 3)

    def test_no_tail_by_default(self):
        data = {"messages": [{"role": "user", "content": "hi"}]}
        inject_language_line(data)
        self.assertEqual([m["role"] for m in data["messages"]], ["system", "user"])

    def test_json_mode_is_left_alone(self):
        # response_format 付き（JSON強制）は注入しない
        data = {"response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": "JSONで返して"}]}
        self.assertFalse(inject_language_line(data))

    def test_user_message_marker_does_not_block_injection(self):
        # 利用者が「出力言語について教えて」と書いただけで注入を止めない
        data = {"messages": [{"role": "user", "content": "出力言語について説明して"}]}
        self.assertTrue(inject_language_line(data))

    def test_custom_line_is_idempotent(self):
        line = "Append: answer in Japanese only."
        data = {"messages": [{"role": "system", "content": "base"}]}
        self.assertTrue(inject_language_line(data, line))
        self.assertFalse(inject_language_line(data, line))

    def test_ignores_bad_payloads(self):
        for bad in (None, [], {"messages": []}, {"messages": "nope"}):
            self.assertFalse(wants_injection(bad))
            self.assertFalse(inject_language_line(bad))

    def test_line_states_the_target_language(self):
        # 2026-12-17: thinking off 用に「推論は英語で」を削り、直す対象を簡体字・中国語に狭めた
        self.assertIn("出力言語: 日本語", SYSTEM_LINE)
        self.assertIn("簡体字", SYSTEM_LINE)
        self.assertNotIn("常用漢字", SYSTEM_LINE)  # 2026-12-17 apollon: 常用漢字は強すぎるので入れない
        self.assertNotIn("推論は英語", SYSTEM_LINE)


if __name__ == "__main__":
    unittest.main()
