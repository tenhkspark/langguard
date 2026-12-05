#!/usr/bin/env python3
"""langguard — 日本語の出力に混ざった中国語（簡体字・中国語の助詞）を見つける。

狙い: 多言語モデルが日本語の応答に中国語を混ぜる事故を、
モデルを替えずに「入口の指示」＋「出口の検査」の2段で抑える。

    from langguard import check
    r = check("わたしは入口で检查します。")
    r.verdict        # 'FAIL'
    r.summary()      # 'FAIL: 2 hits (简/检=2, 語=0) cjk=11'

CLI:
    langguard.py check FILE...        # ファイル/ディレクトリを検査、FAILで exit 1
    langguard.py text "..."           # 文字列を検査
    langguard.py prompt               # 入口に差し込む system 行を表示
    langguard.py table                # 判定に使う字表の数

依存なし（Python 3.9+ 標準ライブラリのみ）。データは同梱の data/simplified_only.txt。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
TABLE_PATH = os.path.join(HERE, "data", "simplified_only.txt")

# --- 日本語散文ではまず出ない中国語の機能語 ---------------------------------
# 単字は簡体字表と重なるものが多い。ここは「表に無い物」と「語単位で強い証拠」を入れる。
# 判定は文書全体で数えるので、1回のヒットは WARN に留まり FAIL にはならない。
# 強い語: 日本語の複合語にまず埋まらない。1つ出たら決定的（引用の外）。
STRONG_WORDS = (
    "我们", "你们", "他们", "这个", "那个", "这样", "那样", "什么", "怎么",
    "应该", "已经", "没有", "不是", "因为", "但是", "虽然", "如果", "时候", "问题",
    "很", "吗", "吧",
)
# 弱い語: 日本語の複合語の一部になりうる（許可以外・研究所以外・適正在庫・呢喃 など）。
# 両隣が漢字なら数えない（複合語ガード）。単独でも重み1。
WEAK_WORDS = ("可以", "所以", "正在", "就是", "还是", "一些", "这些", "那些", "呢")
FUNC_WORDS = STRONG_WORDS + WEAK_WORDS

# 引用（--ignore-quoted）: 日本語の文書が中国語の原文を引くのは正当なので外せる
_QUOTED_PATTERNS = (
    re.compile(r"「[^「」\n]{0,300}」"),
    re.compile(r"『[^『』\n]{0,300}』"),
    re.compile(r"(?m)^\s*>.*$"),
)

# 文脈で意味が変わる字の例外（この組み合わせは日本語として通す）
CONTEXT_EXCEPTIONS = ("刹那", "是非", "目的", "具体的", "呢喃")
# 複合語の中で偶然できる並び（箇所以上・場所所以 など）
_QUOTE_SPAN = re.compile(r"「[^「」]{0,300}」|『[^『』]{0,300}』")   # 入れ子は内側から

_CONTEXT_PATTERNS = (
    re.compile(r"(?:場|箇)所以"),
    re.compile(r"所以上"),
)

# 日本語では使わない中国語の約物（全角読点・全角セミコロン）。1文字で弱い証拠として数える。
CN_PUNCT = "，"   # 中国語の全角読点だけ数える（全角セミコロンは技術文書で使うので除外）

DEFAULT_FAIL_HITS = 3      # これ以上のヒットで FAIL
DEFAULT_FAIL_RATIO = 0.01  # ヒット数 / 漢字数 がこれ以上でも FAIL（長文の薄い混入対策）
MIN_CJK = 100              # 密度判定を使う最小の漢字数（短い文は件数だけで判定）

# 走査前に落とす領域（コード・URL・HTMLコメント）
_STRIP_PATTERNS = (
    re.compile(r"```.*?```", re.S),
    re.compile(r"~~~.*?~~~", re.S),
    re.compile(r"`[^`\n]*`"),
    re.compile(r"<!--.*?-->", re.S),
    re.compile(r"https?://\S+"),
    re.compile(r"\]\([^)\n]*\)"),
)


def load_profile(path: str) -> dict:
    """環境ごとの調整ファイルを読む。

    形式（1行1項目、# から行末はコメント）:
        word   这个词        # 中国語の語として扱う（部分一致・複数可）
        char   这            # 簡体字として扱う字
        allow  简体中文       # 日本語として通す語（誤検出の除外）
        allow_char 这        # 日本語でも使う字（字表から外す）
    値は空白区切りで複数可。
    """
    prof = {"words": [], "chars": [], "allow": [], "allow_chars": [], "fail_hits": None}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            parts = line.split()
            key, vals = parts[0], parts[1:]
            if key == "word":
                prof["words"].extend(vals)
            elif key == "char":
                prof["chars"].extend(vals)
            elif key == "allow":
                prof["allow"].extend(vals)
            elif key == "allow_char":
                prof["allow_chars"].extend(vals)
            elif key == "fail_hits":
                try:
                    prof["fail_hits"] = int(vals[0])
                except (IndexError, ValueError):
                    pass
    return prof


def _apply_profile(prof: dict):
    """(追加語, 追加字, 除外語, 除外字) を返す。None 安全。"""
    if not prof:
        return (), (), (), ()
    return (tuple(prof.get("words") or ()), tuple(prof.get("chars") or ()),
            tuple(prof.get("allow") or ()), tuple(prof.get("allow_chars") or ()))


def load_table(path: str = TABLE_PATH) -> frozenset:
    chars = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or len(line) != 1:
                continue
            chars.add(line)
    return frozenset(chars)


TABLE = load_table()
_HAS_TARGET = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff0c]")
_FAST = {}          # 遅延コンパイル: {"chars": 正規表現, "words": 正規表現}


def _fast_patterns():
    """清浄判定用の1パス正規表現（字表の字か中国語の読み点／既知の語）。初回だけ作る。"""
    if not _FAST:
        _FAST["chars"] = re.compile("[" + re.escape("".join(sorted(TABLE)) + "，") + "]")
        _FAST["words"] = re.compile("|".join(re.escape(w) for w in sorted(FUNC_WORDS, key=len, reverse=True)))
    return _FAST["chars"], _FAST["words"]
_WORDS_SORTED = tuple(sorted(FUNC_WORDS, key=len, reverse=True))   # 行ごとに並べ直さない


def _is_kanji(ch: str) -> bool:
    return bool(ch) and "\u4e00" <= ch <= "\u9fff"


def _cjk_len(text: str) -> int:
    return sum(1 for c in text if "\u4e00" <= c <= "\u9fff")


def _blank(m) -> str:
    """一致部分を空白で潰すが、改行は残す（行番号を保つ）。"""
    return "".join("\n" if ch == "\n" else " " for ch in m.group(0))


def _strip_code(text: str) -> str:
    for pat in _STRIP_PATTERNS:
        text = pat.sub(_blank, text)
    return text


def _mask_exceptions(text: str) -> str:
    for w in CONTEXT_EXCEPTIONS:
        text = text.replace(w, "\u3000" * len(w))
    for pat in _CONTEXT_PATTERNS:
        text = pat.sub(lambda m: "\u3000" * len(m.group(0)), text)
    return text


LABEL = {"PASS": "合格", "WARN": "注意", "FAIL": "不合格"}


@dataclass
class Hit:
    kind: str        # 'simplified' | 'word'
    text: str
    line_no: int
    context: str
    quoted: bool = False   # 日本語の引用「」『』の中か


@dataclass
class Report:
    verdict: str                       # PASS | WARN | FAIL
    simplified: list = field(default_factory=list)   # list[Hit]
    words: list = field(default_factory=list)        # list[Hit]
    cjk: int = 0
    table_hits: dict = field(default_factory=dict)   # char -> count
    weight: int = 0                                  # 重み付けした強さ

    @property
    def hits(self) -> int:
        return len(self.simplified) + len(self.words)

    def summary(self) -> str:
        chars = " ".join(f"{c}x{n}" if n > 1 else c for c, n in
                         sorted(self.table_hits.items(), key=lambda kv: -kv[1]))
        return (f"{LABEL[self.verdict]}: {self.hits}件/強さ{self.weight} "
                f"(中国語の字体={len(self.simplified)}, 中国語の語={len(self.words)}, 漢字={self.cjk if self.cjk >= 0 else '—'})"
                + (f" [{chars}]" if chars else ""))

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict,
            "hits": self.hits,
            "weight": self.weight,
            "cjk": self.cjk if self.cjk >= 0 else None,
            "simplified": [{"char": h.text, "line": h.line_no, "context": h.context}
                           for h in self.simplified],
            "words": [{"word": h.text, "line": h.line_no, "context": h.context,
                       "quoted": h.quoted}
                      for h in self.words],
        }


_PROFILE_CACHE = {"path": None, "mtime": None, "data": {}}


def _default_profile() -> dict:
    """既定の環境プロファイル（あれば）。mtime が変わったら読み直す。"""
    path = default_profile_path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    if _PROFILE_CACHE["path"] != path or _PROFILE_CACHE["mtime"] != mtime:
        _PROFILE_CACHE.update(path=path, mtime=mtime, data=load_profile(path))
    return _PROFILE_CACHE["data"]


def check(text: str, *, table: "frozenset | None" = None, extra_shared=(), fail_hits: int = DEFAULT_FAIL_HITS,
          fail_ratio: float = DEFAULT_FAIL_RATIO, min_cjk: int = MIN_CJK,
          keep_code: bool = False, ignore_quoted: bool = False,
          extra_words=(), extra_chars=(), allow_words=(), allow_chars=(),
          use_profile: bool = True) -> Report:
    """テキスト1本を検査する。"""
    if fail_hits == DEFAULT_FAIL_HITS:
        _env = os.environ.get("LANGGUARD_FAIL_HITS")
        if _env:
            try:
                fail_hits = int(_env)
            except ValueError:
                pass
        elif use_profile and not (extra_words or extra_chars or allow_words or allow_chars):
            _pf = _default_profile().get("fail_hits")
            if isinstance(_pf, int) and _pf > 0:
                fail_hits = _pf
    if use_profile and not (extra_words or extra_chars or allow_words or allow_chars):
        _pw, _pc, _pa, _pac = _apply_profile(_default_profile())
        extra_words, extra_chars, allow_words, allow_chars = _pw, _pc, _pa, _pac
    table = TABLE if table is None else table
    if extra_shared:
        table = table - set(extra_shared)
    if extra_chars:
        table = table | set(extra_chars)
    if allow_chars:
        table = table - set(allow_chars)
    words_extra = tuple(extra_words)
    allow = tuple(allow_words)
    if not _HAS_TARGET.search(text):        # 漢字も中国語の読点も無い（英語・コードだけ）→ 即 PASS
        return Report("PASS", [], [], 0, {})
    body = text if keep_code else _strip_code(text)
    if ignore_quoted:
        for pat in _QUOTED_PATTERNS:
            body = pat.sub(lambda m: "\u3000" * len(m.group(0)), body)
    # 清浄なら行ループに入らずに返す（字表の字・読点・既知の語が1つも無い）。
    # 追加された字・語（extra_/profile）がある時は、見逃しを避けるため今の経路のまま。
    # 追加の字・語があれば無効（見逃す）。allow（除外）だけなら前置走査は上界なので有効。
    if table is TABLE and not (extra_chars or words_extra):
        _cls, _wds = _fast_patterns()
        if not _cls.search(body) and not _wds.search(body):
            return Report("PASS", [], [], -1, {})     # cjk=-1 は「数えていない」
    masked = _mask_exceptions(body)
    cjk = _cjk_len(masked)

    lines = masked.splitlines()
    raw_lines = body.splitlines()
    simplified, words = [], []
    counts = {}

    word_list = _WORDS_SORTED if not words_extra else tuple(sorted(FUNC_WORDS + words_extra, key=len, reverse=True))
    for i, line in enumerate(lines, 1):
        if line.isascii() and "," not in line:   # ASCII 行（コード・英語）はヒットし得ない
            continue
        ctx = (raw_lines[i - 1] if i - 1 < len(raw_lines) else line).strip()[:160]
        # 日本語の引用（「」『』）の中は、他言語の語を引いているだけのことが多い→弱い証拠
        quoted = [False] * len(line)
        for m in (_QUOTE_SPAN.finditer(line) if ("「" in line or "『" in line) else ()):
            for k in range(m.start(), m.end()):
                quoted[k] = True
        # 1) 語単位のヒット（長い語を優先して重なりを消す）
        taken = [False] * len(line)
        # allow（日本語として通す語）を同じ長さの空白に置き換えた行で語を探す（添字は保つ）
        line_wo_allow = line
        for aw in allow:
            if aw and aw in line_wo_allow:
                line_wo_allow = line_wo_allow.replace(aw, "\u3000" * len(aw))
        for w in word_list:
            start = line_wo_allow.find(w)
            while start != -1:
                if not any(taken[start:start + len(w)]):
                    in_quote = quoted[start]
                    end = start + len(w)
                    if w in WEAK_WORDS and not in_quote:
                        left = line[start - 1] if start > 0 else ""
                        right = line[end] if end < len(line) else ""
                        if _is_kanji(left) and _is_kanji(right):
                            start = line_wo_allow.find(w, start + 1)
                            continue          # 複合語の一部（許可以外 等）は数えない
                    for k in range(start, end):
                        taken[k] = True
                    words.append(Hit("word", w, i, ctx, in_quote))
                start = line_wo_allow.find(w, start + 1)
        # 2) 語の範囲外の簡体字だけ数える（二重計上しない）
        for pos, ch in enumerate(line_wo_allow):
            if taken[pos]:
                continue
            if ch in table or ch in CN_PUNCT:
                counts[ch] = counts.get(ch, 0) + 1
                simplified.append(Hit("simplified", ch, i, ctx, quoted[pos]))

    rep = Report("PASS", simplified, words, cjk, counts)
    # 重み: 引用の外の中国語の語は1つで決定的。引用の中の語と簡体字1字は弱い証拠
    strong_set = set(STRONG_WORDS) | set(extra_words)
    strong = sum(1 for h in words if not h.quoted and h.text in strong_set)   # 決定的
    weak = sum(1 for h in words if not h.quoted and h.text not in strong_set) # 弱い語（引用外）
    unquoted_chars = sum(1 for h in simplified if not h.quoted)
    rep.weight = unquoted_chars + weak + 3 * strong
    weak_total = unquoted_chars + weak
    evidence = rep.weight
    if strong or weak_total >= fail_hits:
        rep.verdict = "FAIL"      # 引用の外の中国語の語=1つで決定的／弱い証拠が4つ以上
    elif cjk >= min_cjk and evidence >= 2 and evidence / max(cjk, 1) >= fail_ratio:
        rep.verdict = "FAIL"      # 長文に薄く散った混入（引用の中は数えない）
    elif rep.weight:
        rep.verdict = "WARN"
    elif words:
        rep.verdict = "WARN"      # 引用の中だけ（情報として注意に留める）
    return rep


# --- 環境ごとの調整（tune） ------------------------------------------------
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]{2,}")


def tune(texts, *, extra_words=(), extra_chars=(), allow_words=(), min_count=2, top=40):
    """実出力の見本から、まだ拾えていない中国語の候補語（2〜3字）を頻度順に出す。

    返り値: {"samples": n, "verdicts": {...}, "candidates": [(gram, count), ...]}
    """
    verdicts = {"PASS": 0, "WARN": 0, "FAIL": 0}
    counts = {}
    known = set(FUNC_WORDS) | set(extra_words)
    for text in texts:
        rep = check(text, extra_words=extra_words, extra_chars=extra_chars, allow_words=allow_words)
        verdicts[rep.verdict] += 1
        # 混入のあった行だけを候補の母集団にする（正常な日本語から候補を拾わない）
        if rep.verdict == "PASS":
            continue
        hit_lines = {h.line_no for h in (rep.simplified + rep.words)}
        for i, ln in enumerate(text.split("\n"), 1):
            if i not in hit_lines:
                continue
            for m in _CJK_RUN.finditer(ln):
                run = m.group(0)
                # 既知の語（機能語・プロファイル語）は切り離す（候補が既知語をまたがない）
                for w in sorted(known, key=len, reverse=True):
                    if w and w in run:
                        run = run.replace(w, "\u3000")
                for seg in run.split("\u3000"):
                    for n in (3, 2):
                        for k in range(len(seg) - n + 1):
                            g = seg[k:k + n]
                            if g in known:
                                continue
                            if not any(c in TABLE or c in CN_PUNCT for c in g):
                                continue      # 日本語の語（日本語・説明 など）は候補にしない
                            counts[g] = counts.get(g, 0) + 1
    cands = [(g, c) for g, c in counts.items() if c >= min_count]
    # 重なりを落とす: 長い語の部分列で、出現数がほぼ同じものは捨てる
    cands.sort(key=lambda x: (-x[1], -len(x[0]), x[0]))
    kept = []
    for g, c in cands:
        if any(g != k and g in k and c <= kc for k, kc in kept):
            continue
        kept.append((g, c))
    return {"samples": len(texts), "verdicts": verdicts, "candidates": kept[:top]}


def profile_text(words=(), chars=(), allow=(), allow_chars=()):
    """プロファイル雛形の文字列を作る（貼り付け用）。"""
    out = ["# langguard 環境プロファイル（この環境だけで効く調整）"]
    if chars:
        out += [f"char {c}" for c in chars]
    if words:
        out += [f"word {w}" for w in words]
    if allow:
        out += [f"allow {w}" for w in allow]
    if allow_chars:
        out += [f"allow_char {c}" for c in allow_chars]
    return "\n".join(out) + "\n"


def load_samples(paths):
    """見本を読む（1本＝空行区切り）。読めないパスは stderr に出して飛ばす。"""
    texts = []
    for p in paths:
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                texts.extend(t for t in f.read().split("\n\n") if t.strip())
        except OSError as e:
            print(f"skip {p}: {e}", file=sys.stderr)
    return texts


def calibrate(texts, *, min_count=2, top=5, apply=False, profile_path=None,
              extra_words=(), extra_chars=(), allow_words=(), allow_chars=()):
    """見本から候補を出し、必要ならプロファイルに足して、前後の判定を実測して返す。

    返り値: {"samples", "candidates", "before", "after", "applied", "profile"}
    """
    base = tune(texts, extra_words=extra_words, extra_chars=extra_chars,
                allow_words=allow_words, min_count=min_count, top=top)
    cands = [g for g, _c in base["candidates"][:top]]
    result = {"samples": base["samples"], "candidates": base["candidates"][:top],
              "before": dict(base["verdicts"]), "after": None, "applied": [],
              "profile": profile_path or default_profile_path()}
    if apply and cands:
        old = os.environ.get("LANGGUARD_PROFILE")
        if profile_path:
            os.environ["LANGGUARD_PROFILE"] = profile_path
        try:
            for g in cands:
                append_profile("word", [g])
        finally:
            if profile_path:
                if old is None:
                    os.environ.pop("LANGGUARD_PROFILE", None)
                else:
                    os.environ["LANGGUARD_PROFILE"] = old
        words = tuple(extra_words) + tuple(cands)
        after = {"PASS": 0, "WARN": 0, "FAIL": 0}
        for t in texts:
            r = check(t, extra_words=words, extra_chars=extra_chars,
                      allow_words=allow_words, allow_chars=allow_chars)
            after[r.verdict] += 1
        result["applied"] = cands
        result["after"] = after
        result["profile"] = profile_path or default_profile_path()
    return result


def default_profile_path() -> str:
    return os.environ.get("LANGGUARD_PROFILE") or os.path.expanduser("~/.hermes/langguard-profile.txt")


def append_profile(kind: str, values) -> str:
    """プロファイルに1行足す。kind = word|char|allow|allow_char。同じ項目は二重に書かない。"""
    path = default_profile_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    existing = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2:
                    existing.add((parts[0], parts[1]))
    new = [v for v in values if (kind, v) not in existing]
    if new:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{kind} " + " ".join(new) + "\n")
    return path


# --- 入口（pre-call）に差し込む system 行 -----------------------------------
SYSTEM_LINE = (
    "出力言語: 日本語。本文は日本語の表記規範で書く（常用漢字・ひらがな・カタカナ）。"
    "他の言語の語や字体が混ざった箇所は、日本語に直してから返す。"
    "推論は英語で行い、返す本文は日本語に訳してから返す。"
)
MARKER = "出力言語"                # 既に入っていたら足さない（冪等）
# 末尾（生成の直前）に置く短い再掲。長い文脈では先頭の1行が薄まるので、最後にもう一度だけ置く。
TAIL_LINE = "出力言語: 日本語。他言語の語や字形が混ざったら日本語に直す。"


def _content_text(content) -> str:
    """message.content が str でも parts の list でも文字列にする。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return ""


def _append_line(msg: dict, line: str) -> None:
    content = msg.get("content")
    if isinstance(content, list):
        content.append({"type": "text", "text": "\n\n" + line})
        return
    msg["content"] = (content or "") + "\n\n" + line


def wants_injection(data, line: str = SYSTEM_LINE) -> bool:
    """このリクエストに system 行を足すべきか（足した結果を返さず判定だけ）。"""
    if not isinstance(data, dict):
        return False
    if data.get("response_format"):
        return False        # JSON 強制の呼び手は壊さない
    messages = data.get("messages")
    if not isinstance(messages, list) or not messages:
        return False
    probe = (line or MARKER)[:12]
    for m in messages:
        if isinstance(m, dict) and m.get("role") == "system":
            text = _content_text(m.get("content"))
            if MARKER in text or (probe and probe in text):
                return False
    return True


def inject_language_line(data, line: str = SYSTEM_LINE, tail: str = "") -> bool:
    """data['messages'] を書き換えて言語の行を足す。足したら True。

    先頭: 先頭が system なら末尾に追記（chat template は system を先頭でしか受けない実装が多い）、
    そうでなければ先頭に system を挿す。
    末尾: tail を渡すと、messages の最後に system を1本足す（生成の直前＝長い文脈でも効きやすい）。
    ただし末尾の system を受け付けない chat template もあるので、既定は無効（LANGGUARD_TAIL=1 で有効）。
    同じ文を毎回足すので prefix は決定的＝KVキャッシュは効く。
    """
    if not wants_injection(data, line):
        return False
    messages = data["messages"]
    first = messages[0] if isinstance(messages[0], dict) else None
    if first and first.get("role") == "system":
        _append_line(first, line)
    else:
        messages.insert(0, {"role": "system", "content": line})
    if tail:
        messages.append({"role": "system", "content": tail})
    return True


# --- CLI -------------------------------------------------------------------
def _iter_paths(paths):
    for p in paths:
        if os.path.abspath(p) == TABLE_PATH:      # 字表そのものは検査対象にしない
            continue
        if os.path.isdir(p):
            for dp, dn, fn in os.walk(p):
                dn[:] = [d for d in dn if d not in (".git", "node_modules", "venv", "__pycache__")]
                for f in sorted(fn):
                    if not f.endswith((".md", ".txt", ".rst", ".adoc")):
                        continue
                    path = os.path.join(dp, f)
                    if os.path.abspath(path) == TABLE_PATH:   # 字表そのものは対象外
                        continue
                    yield path
        else:
            yield p


def _check_one(job):
    """並列検査の1件（トップレベルに置く: pickle できる必要がある）。読めない時は None。"""
    path, opts = job
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return path, check(f.read(), **opts)
    except OSError:
        return path, None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="langguard",
        description="日本語の出力に混ざった他言語（中国語の字体・語）を見つける。日本語向けの道具。",
        epilog="終了コード: 0=合格 1=不合格（--fail-on で注意も不合格にできる） 2=使い方の誤り",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="ファイル/ディレクトリを検査")
    c.add_argument("paths", nargs="+")
    c.add_argument("--json", action="store_true", help="機械可読の結果を出す")
    c.add_argument("--fail-hits", type=int, default=DEFAULT_FAIL_HITS, help="何ヒットで不合格にするか（既定3）")
    c.add_argument("--fail-ratio", type=float, default=DEFAULT_FAIL_RATIO, help="ヒット数/漢字数の比でも不合格（既定0.01）")
    c.add_argument("--min-cjk", type=int, default=MIN_CJK, help=f"比を見る最小の漢字数（既定{MIN_CJK}）")
    c.add_argument("--extra-shared", action="append", default=[],
                   help="日本語でも使う字を1行1字で足す（誤検出の除外）")
    c.add_argument("--keep-code", action="store_true", help="コードブロックも走査する")
    c.add_argument("--ignore-quoted", action="store_true", help="「」『』と > 引用行を走査しない")
    c.add_argument("--quiet", action="store_true", help="合格したファイルは黙る")
    c.add_argument("--fail-on", choices=("fail", "warn"), default="fail",
                   help="warn を付けると「注意」でも終了コード1")
    c.add_argument("--profile", help="環境プロファイル（既定: LANGGUARD_PROFILE か ~/.hermes/langguard-profile.txt。あれば自動で読む）")
    c.add_argument("--no-profile", action="store_true", help="環境プロファイルを読まない")
    c.add_argument("--exclude", action="append", default=[], metavar="TEXT",
                   help="パスにこの文字列を含むファイルを飛ばす（例: --exclude samples）。複数指定可")

    t = sub.add_parser("text", help="文字列を検査")
    t.add_argument("text", nargs="?")
    t.add_argument("--json", action="store_true")
    t.add_argument("--profile")
    t.add_argument("--no-profile", action="store_true")
    t.add_argument("--fail-on", choices=("fail", "warn"), default="fail")
    t.add_argument("--fail-hits", type=int, default=DEFAULT_FAIL_HITS)
    t.add_argument("--ignore-quoted", action="store_true")

    pr = sub.add_parser("profile", help="環境プロファイル（追加語・字・除外語）")
    pr.add_argument("action", choices=("show", "add-word", "add-char", "allow-word", "allow-char"))
    pr.add_argument("values", nargs="*")
    pr.add_argument("--path")

    tu = sub.add_parser("tune", help="実出力の見本から、まだ拾えない候補語を出す")
    tu.add_argument("paths", nargs="+")
    tu.add_argument("--min-count", type=int, default=2)
    tu.add_argument("--top", type=int, default=40)
    tu.add_argument("--profile")
    tu.add_argument("--no-profile", action="store_true")

    cal = sub.add_parser("calibrate", help="見本から候補を出し、足して前後の判定を実測（中国語が多い環境向け）")
    cal.add_argument("paths", nargs="+")
    cal.add_argument("--min-count", type=int, default=2, help="候補にする最小の出現数（既定2）")
    cal.add_argument("--top", type=int, default=5, help="採用する候補の上限（既定5）")
    cal.add_argument("--apply", action="store_true", help="候補をプロファイルに足して、前後の判定を実測する")
    cal.add_argument("--profile", help="書き込むプロファイル（既定: LANGGUARD_PROFILE か ~/.hermes/langguard-profile.txt）")
    cal.add_argument("--no-profile", action="store_true", help="既存プロファイルを読まない")

    sub.add_parser("prompt", help="入口に差し込む system 行を表示")
    sub.add_parser("table", help="字表の大きさを表示")

    s = sub.add_parser("snippet", help="配線の雛形を表示")
    s.add_argument("target", nargs="?", choices=("litellm", "openai", "python", "git-hook", "hermes", "ci", "client"),
                   help="対象（省略すると一覧）")

    a = ap.parse_args(argv)

    if a.cmd == "prompt":
        print(SYSTEM_LINE)
        return 0
    if a.cmd == "table":
        print(f"{len(TABLE)} 字 ({TABLE_PATH})")
        return 0
    if a.cmd == "snippet":
        from snippets import SNIPPETS
        if a.target is None:
            print("対象: " + ", ".join(SNIPPETS))
            return 0
        head = "" if a.target == "hermes" else "# 差し込む system 行:\n#   " + SYSTEM_LINE + "\n\n"
        print(head + SNIPPETS[a.target], end="")
        if a.target == "hermes":
            print("#   " + SYSTEM_LINE)
        return 0

    if a.cmd == "profile":
        path = a.path or default_profile_path()
        if a.action == "show":
            if os.path.exists(path):
                print(f"# {path}")
                print(open(path, encoding="utf-8").read().rstrip())
            else:
                print(f"# プロファイルはまだありません: {path}")
            return 0
        kind = {"add-word": "word", "add-char": "char",
                "allow-word": "allow", "allow-char": "allow_char"}[a.action]
        if not a.values:
            print("追加する語・字を指定してください", file=sys.stderr)
            return 2
        if a.path:
            os.environ["LANGGUARD_PROFILE"] = a.path
        where = append_profile(kind, a.values)
        print(f"{kind} を追加: {' '.join(a.values)} -> {where}")
        return 0

    # 環境プロファイル（あれば自動で読む）。--no-profile か --profile 指定時は自動読み込みを止める
    prof = {}
    no_prof = bool(getattr(a, "no_profile", False))
    explicit = bool(getattr(a, "profile", None))
    prof_path = getattr(a, "profile", None) or default_profile_path()
    if not no_prof and prof_path and os.path.exists(prof_path):
        prof = load_profile(prof_path)
    pw, pc, pa, pac = _apply_profile(prof)

    if a.cmd == "calibrate":
        texts = load_samples(_iter_paths(a.paths))
        if not texts:
            print("見本がありません（ファイルかディレクトリを指定してください）", file=sys.stderr)
            return 2
        r = calibrate(texts, min_count=a.min_count, top=a.top, apply=a.apply,
                      profile_path=(a.profile or None),
                      extra_words=pw, extra_chars=pc, allow_words=pa, allow_chars=pac)
        b, af = r["before"], r["after"]
        print(f"見本 {r['samples']}本: 前 不合格={b['FAIL']} 注意={b['WARN']} 合格={b['PASS']}")
        if not r["candidates"]:
            print("追加候補はありません（既存の語・字で拾えています）")
            return 0
        print("候補（頻度順・上から --top 件まで採用）: " + "  ".join(f"{g}({c})" for g, c in r["candidates"]))
        if a.apply:
            print(f"採用: {' '.join(r['applied'])} -> {r['profile']}")
            print(f"後 不合格={af['FAIL']} 注意={af['WARN']} 合格={af['PASS']}")
            print("次: ホールドアウトで check。注意→不合格（または不合格が増える）なら検出が強くなった。正常な日本語で新しい不合格が出ないことも確かめる")
        else:
            print("適用するには --apply を付ける（付けなければ何も書き換えない）")
        return 0

    if a.cmd == "tune":
        texts = load_samples(_iter_paths(a.paths))
        r = tune(texts, extra_words=pw, extra_chars=pc, allow_words=pa,
                 min_count=a.min_count, top=a.top)
        print(f"見本 {r['samples']}本: 不合格={r['verdicts']['FAIL']} 注意={r['verdicts']['WARN']} 合格={r['verdicts']['PASS']}")
        if not r["candidates"]:
            print("追加候補はありません（既存の語・字で拾えています）")
            return 0
        print("\n追加候補（混入のあった行から、まだ知らない2〜3字。頻度順）:")
        for g, c in r["candidates"]:
            print(f"  {c:3d}  {g}")
        print("\n# 採るものだけプロファイルに足す（例）:")
        print(profile_text(words=[g for g, _ in r["candidates"][:10]]), end="")
        return 0

    extra = set()
    if getattr(a, "extra_shared", None):
        for path in a.extra_shared:
            with open(path, encoding="utf-8") as f:
                extra |= {ln.strip() for ln in f if ln.strip() and not ln.startswith("#")}

    if a.cmd == "text":
        text = sys.stdin.read() if a.text in (None, "-") else a.text
        rep = check(text, extra_shared=extra, extra_words=pw, extra_chars=pc,
                    allow_words=pa, allow_chars=pac, use_profile=False,
                    ignore_quoted=a.ignore_quoted, fail_hits=a.fail_hits)
        if a.json:
            print(json.dumps(rep.to_dict(), ensure_ascii=False, indent=2))
        else:
            print(rep.summary())
            for h in rep.simplified[:20]:
                print(f"  L{h.line_no}: 簡体字 {h.text}")
            for h in rep.words[:20]:
                print(f"  L{h.line_no}: 中国語の語 {h.text}")
        bad = rep.verdict == "FAIL" or (a.fail_on == "warn" and rep.verdict == "WARN")
        return 1 if bad else 0

    paths = [p for p in _iter_paths(a.paths)
             if not any(x and x in p for x in getattr(a, "exclude", []) or [])]
    opts = dict(extra_shared=extra, fail_hits=a.fail_hits, fail_ratio=a.fail_ratio,
                min_cjk=a.min_cjk, keep_code=a.keep_code, ignore_quoted=a.ignore_quoted,
                extra_words=pw, extra_chars=pc, allow_words=pa, allow_chars=pac,
                use_profile=False)
    rank = {"PASS": 0, "WARN": 1, "FAIL": 2}
    results, worst = [], 0
    # ファイルが多い時だけ並列化（少ない時はプロセス起動の方が高い）
    use_pool = (a.cmd == "check" and len(paths) >= 16 and (os.cpu_count() or 1) > 1
                and os.environ.get("LANGGUARD_NO_POOL", "") not in ("1", "true", "yes"))
    if use_pool:
        import concurrent.futures as cf
        with cf.ProcessPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as ex:
            for p, rep in ex.map(_check_one, [(p, opts) for p in paths]):
                if rep is None:
                    print(f"skip {p}: 読めません", file=sys.stderr)
                    continue
                results.append((p, rep))
                worst = max(worst, rank[rep.verdict])
    else:
        for p in paths:
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError as e:
                print(f"skip {p}: {e}", file=sys.stderr)
                continue
            rep = check(text, **opts)
            results.append((p, rep))
            worst = max(worst, rank[rep.verdict])

    if not results:
        print("検査できるファイルがありませんでした（パスを確認してください）", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps({p: r.to_dict() for p, r in results}, ensure_ascii=False, indent=2))
    else:
        for p, r in results:
            if a.quiet and r.verdict == "PASS":
                continue
            print(f"{LABEL[r.verdict]} {p}  {r.summary().split(': ', 1)[1]}")
        bad = sum(1 for _, r in results if r.verdict == "FAIL")
        warn = sum(1 for _, r in results if r.verdict == "WARN")
        print(f"\n{len(results)}本: 不合格={bad} 注意={warn} 合格={len(results)-bad-warn}")
    threshold = 1 if a.fail_on == "warn" else 2
    return 1 if worst >= threshold else 0


if __name__ == "__main__":
    sys.exit(main())
