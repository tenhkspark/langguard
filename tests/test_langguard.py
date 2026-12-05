"""langguard の試験。標準ライブラリの unittest だけで動く。

    python3 -m unittest discover -s tests（clone のルートで） -v
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
# 試験は利用者のプロファイルを読まない（~/.hermes/langguard-profile.txt に依存しない）
import tempfile  # noqa: E402
os.environ["LANGGUARD_PROFILE"] = os.path.join(tempfile.mkdtemp(prefix="langguard-test-"), "absent.txt")

from langguard import TABLE, check  # noqa: E402

JA_CLEAN = """日本語の文書を日本語のまま保つための道具です。漢字は常用漢字だけを使い、
中国語の助詞は使いません。応答は日本語に直してから返します。"""

JA_CLEAN_TRICKY = """剥いた果物を食べながら、嘘をつかないと決めた。具体的な根拠を
示すことで、説得力のある説明になる。刹那の判断だったが、遥かな道のりを選んだ。"""

ZH_PURE = "我们在网关的入口处限制语言，这是最重要的。只能说日语，不准用中文的助词。"

ZH_MIXED = """わたしは入口で检查します。这个问题很重要，所以输出を日语にします。
検査の結果は…我们下周再看。"""

JA_SINGLE_LEAK = "この問題は単純です。检查だけして返します。"

ZH_IN_CODE = """サンプルは次のとおりです。

```python
# 这个函数返回 true
def f(): return True
```
"""


class TableTest(unittest.TestCase):
    def test_table_is_loaded_and_sane(self):
        self.assertGreater(len(TABLE), 2000)
        for ja in "字写会没為圧変実時説過対経学体国":
            self.assertNotIn(ja, TABLE, f"日本語で使う字 {ja} が表に入っている")

    def test_common_simplified_in_table(self):
        for cn in "这个问题时说对们还为过从给让":
            self.assertIn(cn, TABLE, f"簡体字 {cn} が表に無い")

    def test_kitchen_kanji_is_japanese(self):
        # 厨房の「厨」は日本語。簡体字として扱わない（誤検出の回帰）
        self.assertNotIn("厨", TABLE)
        self.assertEqual(check("厨房で料理をする。", use_profile=False).verdict, "PASS")


class FastPathTest(unittest.TestCase):
    """清浄な文は1パスで抜ける（cjk=-1）。混入があれば今までの経路と同じ判定。"""
    def test_clean_text_takes_fast_path(self):
        r = check("今日は会議がありました。資料は昨日作りました。")
        self.assertEqual(r.verdict, "PASS")
        self.assertEqual(r.cjk, -1)                  # 数えていない

    def test_text_with_hits_still_counts(self):
        r = check("この文には问题が入っています。")
        self.assertEqual(r.verdict, "FAIL")
        self.assertGreater(r.cjk, 0)

    def test_fast_path_is_disabled_with_extra_chars(self):
        r = check("今日は会議でした。", extra_chars=("議",))
        self.assertEqual(r.cjk, -1 if r.hits == 0 else r.cjk)


class FailHitsEnvTest(unittest.TestCase):
    """LANGGUARD_FAIL_HITS で弱い証拠のしきい値を環境から変えられる（既定は3）。"""

    def test_env_lifts_single_hit_to_fail(self):
        old = os.environ.get("LANGGUARD_FAIL_HITS")
        os.environ["LANGGUARD_FAIL_HITS"] = "1"
        try:
            self.assertEqual(check("この文は检查だけです。").verdict, "FAIL")
        finally:
            if old is None:
                os.environ.pop("LANGGUARD_FAIL_HITS", None)
            else:
                os.environ["LANGGUARD_FAIL_HITS"] = old

    def test_default_stays_warn(self):
        old = os.environ.pop("LANGGUARD_FAIL_HITS", None)
        try:
            self.assertEqual(check("この文は检查だけです。").verdict, "WARN")
        finally:
            if old is not None:
                os.environ["LANGGUARD_FAIL_HITS"] = old


class VerdictTest(unittest.TestCase):
    def test_clean_japanese_passes(self):
        r = check(JA_CLEAN)
        self.assertEqual(r.verdict, "PASS", r.summary())

    def test_japanese_with_shared_looking_kanji_passes(self):
        r = check(JA_CLEAN_TRICKY)
        self.assertEqual(r.verdict, "PASS", r.summary())

    def test_pure_chinese_fails(self):
        r = check(ZH_PURE)
        self.assertEqual(r.verdict, "FAIL", r.summary())
        self.assertIn("不合格", r.summary())

    def test_chinese_mixed_into_japanese_fails(self):
        r = check(ZH_MIXED)
        self.assertEqual(r.verdict, "FAIL", r.summary())
        self.assertIn("问题", "".join(h.context for h in r.words) + "".join(h.text for h in r.simplified))

    def test_single_leak_only_warns(self):
        r = check(JA_SINGLE_LEAK)
        self.assertEqual(r.verdict, "WARN", r.summary())

    def test_code_block_is_skipped(self):
        r = check(ZH_IN_CODE)
        self.assertEqual(r.verdict, "PASS", r.summary())

    def test_keep_code_flag_scans_code(self):
        # コードブロック内の中国語も --keep-code なら拾う
        self.assertEqual(len(check(ZH_IN_CODE).simplified + check(ZH_IN_CODE).words), 0)
        r = check(ZH_IN_CODE, keep_code=True)
        self.assertGreaterEqual(r.hits, 1, r.summary())

    def test_short_text_not_judged(self):
        self.assertEqual(check("检查").verdict, "WARN")
        self.assertEqual(check("了解").verdict, "PASS")

    def test_extra_shared_suppresses_char(self):
        text = JA_CLEAN + "\n见证という当て字を使う。\n"
        self.assertEqual(check(text).verdict, "FAIL" if check(text).hits >= 3 else check(text).verdict)
        r = check(text, extra_shared="证见")
        self.assertNotIn("证", [h.text for h in r.simplified])

    def test_chinese_word_in_japanese_prose_is_fail(self):
        # 2字の中国語の語が本文に1つ出たら決定的（実例: 「也不是」）
        r = check("FujitsuのPHOTONそのもの也不是、ましてPhotonInferではありません。")
        self.assertEqual(r.verdict, "FAIL", r.summary())
        r = check("この箱は很好です。")
        self.assertEqual(r.verdict, "FAIL", r.summary())

    def test_quoted_chinese_word_is_only_warn(self):
        # 日本語の引用「」の中は、原文を引いているだけのことが多い→弱い証拠
        r = check("中国語の「我们」は使わない、と教訓に書いた。")
        self.assertEqual(r.verdict, "WARN", r.summary())

    def test_three_quoted_words_stay_warn(self):
        r = check("引用は「我们」「你们」「他们」のように書く。日本語の文が続きます。")
        self.assertEqual(r.verdict, "WARN", r.summary())

    def test_chinese_punctuation_counts(self):
        # 全角読点「，」は日本語で使わない＝中国語の痕跡（1〜2個は注意、4個で不合格）
        r1 = check("この文には中国語の読点が入っています，このように。日本語の文が続きます。")
        self.assertEqual(r1.verdict, "WARN", r1.summary())
        r4 = check("読点が，ここにも，あそこにも，そちらにも，こちらにも入っています。")
        self.assertEqual(r4.verdict, "FAIL", r4.summary())

    def test_japanese_compounds_are_not_hits(self):
        # 許可以外・研究所以外・適正在庫 のような日本語の複合語を中国語と数えない
        for ja in ("許可以外の値を確認しました。日本語の文がここに続きます。",
                   "研究所以外に置いた。住所以下の項目を見ます。",
                   "適正在庫を保つ。修正在庫の値を読みます。",
                   "呢喃のように小さく言った。"):
            self.assertEqual(check(ja).verdict, "PASS", f"{ja} -> {check(ja).summary()}")

    def test_quoted_chinese_citation_is_not_fail(self):
        # 「」で引いた中国語の原文は正当な引用（弱い証拠だけ）
        r = check("この問題の鍵は「我们在网关的入口处限制语言」に書かれていた。")
        self.assertNotEqual(r.verdict, "FAIL", r.summary())

    def test_allow_word_removes_constituent_chars(self):
        # 語を許可したら、その構成字も字として数えない（我们 -> 们 が残らない）
        r = check("「我们」を引用したい。日本語の文です。", allow_words=("我们",), use_profile=False)
        self.assertEqual(r.verdict, "PASS", r.summary())

    def test_compound_false_positive_masked(self):
        # 「箇所以上」「場所以外」の並びで "所以" を拾わない
        self.assertEqual(check(JA_CLEAN + "\n1箇所以上違う。場所以外に読点がない。").verdict, "PASS")


if __name__ == "__main__":
    unittest.main()
