"""langguard の Hermes プラグイン — 返答の出口で日本語の表記を確かめる。

何をするか: ターンの最後に1回だけ、返答本文を langguard で走査する。引用（「」『』）の外に
中国語の語や簡体字が混ざっていたら（判定 FAIL）、その箇所だけを日本語に直した本文を返す。
Hermes はこの返り値で最終文を置き換え、保存もその文で行う。

ストリーミング: hold_stream を付けないので、生成中のトークン表示はそのまま。ターン終了時に
「直した最終文」で上書きされる（desktop は response_transformed を受けて置き換える）。

費用: 走査は 20,000 字でも 0.5ms 程度。直す生成は混入が見つかった時だけ走る（300 トークンで約3秒）。

設定（環境変数）:
  LANGGUARD_HOME           langguard 本体のディレクトリ（既定: このプラグインの親ディレクトリ）
  LANGGUARD_REPAIR_BASE    直す生成に使う OpenAI 互換の入口（既定: http://127.0.0.1:4000/v1）
  LANGGUARD_REPAIR_MODEL   そのモデル名（既定: deepseek-v4.1-flash）
  LANGGUARD_PLUGIN_SKIP=1  このプラグインを切る
  LANGGUARD_PLUGIN_LOG     記録先（既定: ~/.hermes/logs/langguard-plugin.log）

直さない場合: 返答の大半が仮名でない（＝意図して他言語で書いた返答）は触らない。直した結果が
また FAIL だった場合も、元の文をそのまま返す（悪化させない）。
"""
from __future__ import annotations

import json
import logging
import time
import os
import re
import sys
import urllib.request
from datetime import datetime

logger = logging.getLogger(__name__)

_KANA = re.compile("[\u3041-\u309f\u30a1-\u30ff]")
_CJK = re.compile("[\u4e00-\u9fff]")


def _langguard_home() -> str:
    env = os.environ.get("LANGGUARD_HOME")
    if env:
        return env
    here = os.path.dirname(os.path.realpath(__file__))       # プラグインの実体（symlink 解決済み）
    return os.path.dirname(here)                             # 親 = langguard のルート


def _load_langguard():
    home = _langguard_home()
    if home not in sys.path:
        sys.path.insert(0, home)
    import langguard  # noqa: F401  (同リポジトリの本体)
    return langguard


def _log(line: str) -> None:
    path = os.environ.get("LANGGUARD_PLUGIN_LOG") or os.path.expanduser("~/.hermes/logs/langguard-plugin.log")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} {line}\n")
    except OSError:
        pass


def _looks_japanese(text: str) -> bool:
    """仮名が3字以上で、漢字に対する仮名の比率が15%以上なら日本語とみなす。

    短い純中国語（14字など）を「日本語」と誤判定して校正してしまうのを防ぐ。
    """
    kana = len(_KANA.findall(text))
    cjk = len(_CJK.findall(text))
    if kana < 3:
        return False
    return kana / max(kana + cjk, 1) >= 0.15


REPAIR_SYSTEM = (
    "あなたは日本語の校正者。入力の本文から、中国語の語・簡体字・中国語の言い回しだけを見つけ、"
    "日本語に直す。それ以外は1字も変えない（Markdown、コードブロック、URL、数値、固有名詞、"
    "行の順序、改行をそのまま保つ）。説明や前置きを書かず、直した本文だけを返す。"
)


_MODEL_IDS: dict[str, list[str]] = {}


def _model_ids(base: str) -> list[str]:
    """板の /v1/models を読む（5秒・キャッシュ）。読めなければ空。"""
    key = base.rstrip("/")
    if key in _MODEL_IDS:
        return _MODEL_IDS[key]
    try:
        with urllib.request.urlopen(key + "/models", timeout=5) as r:
            data = json.loads(r.read().decode("utf-8"))
        ids = [str(m.get("id")) for m in (data.get("data") or []) if m.get("id")]
    except Exception:
        ids = []
    _MODEL_IDS[key] = ids
    return ids


def _pick_model(base: str) -> str:
    """モデル名が渡されなかった時は、ゲートウェイの /v1/models の先頭を使う。"""
    ids = _model_ids(base)
    return ids[0] if ids else ""


def _resolve_repair_model(base: str, requested: str) -> str:
    """修復に使うモデル名を決める。

    環境変数が最優先。なければターンのモデルが板にあるか確認し、無ければ
    chat-api → deepseek-v4.1-flash → 先頭 の順に、板にある名前へ寄せる。
    DeepSeek API の `deepseek-flash` のような「板に無い名前」で 400 になるのを防ぐ。
    """
    explicit = os.environ.get("LANGGUARD_REPAIR_MODEL")
    if explicit:
        return explicit
    ids = _model_ids(base)
    if not ids:
        return requested or ""
    if requested and requested in ids:
        return requested
    for candidate in ("chat-api", "deepseek-v4.1-flash", "DeepSeek V4.1 Flash 1017"):
        if candidate in ids:
            return candidate
    return ids[0]


def _post_chat(system: str, user: str, max_tokens: int, timeout: int, model: str) -> str | None:
    """校正用の1往復（両方の直し方で共通）。失敗は None。"""
    base = (os.environ.get("LANGGUARD_REPAIR_BASE") or "http://127.0.0.1:4000/v1").rstrip("/")
    model = _resolve_repair_model(base, model)
    body = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.1,
        # このエンジンは既定で推論トークンが max_tokens を食い、content が空で返る。
        # 校正は思考不要なので切る（実測: thinking なしで 5倍速・本文が返る）。
        "chat_template_kwargs": {"thinking": False},
        "max_tokens": max_tokens,
    }
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        out = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
        return out.strip() or None
    except Exception as exc:
        _log(f"repair-error {type(exc).__name__}: {exc}")
        return None


def _repair(text: str, model: str = "") -> str | None:
    return _post_chat(REPAIR_SYSTEM, text,
                      min(8000, max(512, int(len(text) * 1.2) + 256)), 20, model)


LINE_SYSTEM = (
    "あなたは日本語の校正者。入力は本文の1行。その行に含まれる中国語の語・簡体字・中国語の言い回しだけを"
    "日本語に直し、直した1行だけを返す。行を増やさない。改行を入れない。Markdown・コード・URL・数値・"
    "固有名詞・行頭の記号やインデントはそのまま保つ。説明や前置きを書かない。"
)

MAX_REPAIR_LINES = 8          # 1ターンで直す行の上限（生成コストの上限でもある）


def _repair_line(line: str, model: str = "") -> str | None:
    """1行だけ直す。返り値は1行（改行を含まない）か None。"""
    out = _post_chat(LINE_SYSTEM, line, min(1024, max(128, int(len(line) * 2) + 64)), 8, model)
    if not out or "\n" in out:
        return None
    return out


def _fenced_lines(lines):
    """コードフェンス内の行番号（1始まり）を返す。"""
    inside, fenced = False, set()
    for i, ln in enumerate(lines, 1):
        if ln.lstrip().startswith("```") or ln.lstrip().startswith("~~~"):
            inside = not inside
            fenced.add(i)
            continue
        if inside:
            fenced.add(i)
    return fenced


def _line_repairs(lg, text, rep, session_id, model):
    """混入した行だけを直して貼り戻す（長文・コード混じりでも安全）。"""
    lines = text.split("\n")
    fenced = _fenced_lines(lines)
    bad = sorted({h.line_no for h in (rep.simplified + rep.words)})
    targets = [n for n in bad if 1 <= n <= len(lines) and n not in fenced and lines[n - 1].strip()]
    todo, skipped = targets[:MAX_REPAIR_LINES], max(0, len(targets) - MAX_REPAIR_LINES)
    if not todo:
        _log(f"skip-no-line session={session_id} {rep.summary()}")
        return None
    changed = 0
    deadline = time.time() + 20          # Hermes のフック上限(既定30秒)内に収める
    for n in todo:
        if time.time() > deadline:
            _log(f"line-deadline session={session_id} stopped_after={changed}")
            break
        orig = lines[n - 1]
        fixed = _repair_line(orig, model)
        if not fixed or fixed == orig:
            continue
        ratio = len(fixed) / max(len(orig), 1)
        if not (0.6 <= ratio <= 1.5):
            _log(f"line-rejected L{n} len {len(orig)}->{len(fixed)} ({ratio:.2f})")
            continue
        try:
            if lg.check(fixed).verdict == "FAIL":
                _log(f"line-not-clean L{n}")
                continue
        except Exception:
            continue
        lines[n - 1] = fixed
        changed += 1
    if not changed:
        _log(f"line-repairs-none session={session_id} targets={len(targets)}")
        return None
    out = "\n".join(lines)
    try:
        after = lg.check(out)
        if after.verdict == "FAIL":
            _log(f"fixed-lines-partial session={session_id} lines={changed}/{len(targets)} "
                 f"remaining={after.summary()}")
        else:
            _log(f"fixed-lines session={session_id} model={model} lines={changed}/{len(targets)} "
                 f"skipped={skipped}")
    except Exception:
        pass
    return out


def _retry_full_repair(lg, text, rep, session_id, model):
    """行の直しでも残った時、全体校正をもう1回だけ試す（短い残りを拾う）。"""
    fixed = _repair(text, model)
    if not fixed:
        return None
    try:
        after = lg.check(fixed)
    except Exception:
        return None
    if after.verdict == "FAIL":
        _log(f"retry-not-clean session={session_id} {after.summary()}")
        return None
    ratio = len(fixed) / max(len(text), 1)
    if not (0.8 <= ratio <= 1.25):
        _log(f"retry-rejected session={session_id} len {len(text)}->{len(fixed)} ({ratio:.2f})")
        return None
    _log(f"fixed-retry session={session_id} model={model} {rep.summary()} -> {after.summary()}")
    return fixed


def _fallback_line_repairs(lg, text, rep, session_id, model, started):
    """全体の校正が部分的・要約・失敗の時、元の文の混入行だけを直して貼り戻す。

    全体校正は文脈を保ちやすいが、長い文や複数行で一部だけ残ることがある。
    元の文を行単位で直せば、内容を削らずに残りを消せる。行でも直らない時は、
    時間が残っていれば全体校正をもう1回だけ試す（失敗なら None）。
    """
    out = _line_repairs(lg, text, rep, session_id, model)
    if out is not None:
        try:
            after = lg.check(out)
        except Exception:
            after = None
        if after is not None and after.verdict != "FAIL":
            ratio = len(out) / max(len(text), 1)
            if 0.8 <= ratio <= 1.25:
                _log(f"fixed-lines-fallback session={session_id} model={model} {rep.summary()} -> {after.summary()}")
                return out
            _log(f"line-fallback-rejected session={session_id} len {len(text)}->{len(out)} ({ratio:.2f})")
        elif after is not None:
            _log(f"line-fallback-not-clean session={session_id} {after.summary()}")
    if time.time() - started < 12:
        return _retry_full_repair(lg, text, rep, session_id, model)
    return None


def transform_llm_output(response_text: str = "", session_id: str = "", model: str = "",
                         platform: str = "", turn_id: str = "", **_kwargs) -> str | None:
    """Hermes の transform_llm_output。直した本文を返す／触らない時は None。"""
    if os.environ.get("LANGGUARD_PLUGIN_SKIP", "").lower() in ("1", "true", "yes"):
        return None
    started = time.time()
    if not isinstance(response_text, str) or len(response_text) < 12:
        return None
    try:
        lg = _load_langguard()
        rep = lg.check(response_text)
    except Exception as exc:
        _log(f"check-error {type(exc).__name__}: {exc}")
        return None
    if os.environ.get("LANGGUARD_PLUGIN_VERBOSE", "").lower() in ("1", "true", "yes"):
        _log(f"check session={session_id} platform={platform} {rep.summary()}")
    if rep.verdict != "FAIL":
        return None
    # 2026-12-17: 仮名が無い純中国語の長文（例: kana 0 / cjk 60）も FAIL なら直す。
    # 短い純中国語の引用は従来どおり skip（誤って直さない）。apollon 裁定。
    if not _looks_japanese(response_text) and not (rep.verdict == "FAIL" and rep.cjk >= 30):
        _log(f"skip-not-japanese session={session_id} {rep.summary()}")
        return None
    code_heavy = response_text.count("```") >= 2 or response_text.count("`") >= 12
    # 短くコードも少ない返答は、本文全体を1回で直す（文脈が保たれて品質が高い）。
    # 長文・コード混じりは、混入した行だけを行単位で直して貼り戻す（要約事故と長い生成を避ける）。
    if len(response_text) > 3000 or code_heavy or rep.weight > 12:
        return _line_repairs(lg, response_text, rep, session_id, model)

    fixed = _repair(response_text, model)
    if not fixed:
        _log(f"repair-failed session={session_id} {rep.summary()}")
        return _fallback_line_repairs(lg, response_text, rep, session_id, model, started)
    try:
        after = lg.check(fixed)
    except Exception:
        after = None
    if after is not None and after.verdict == "FAIL":
        _log(f"repair-not-clean session={session_id} before={rep.weight} after={after.weight}")
        return _fallback_line_repairs(lg, response_text, rep, session_id, model, started)
    # 校正は本文の置き換え。長さが大きく変わるなら要約・切り詰めの事故なので採用しない
    ratio = len(fixed) / max(len(response_text), 1)
    if not (0.8 <= ratio <= 1.25):
        _log(f"repair-rejected session={session_id} len {len(response_text)}->{len(fixed)} ({ratio:.2f})")
        return _fallback_line_repairs(lg, response_text, rep, session_id, model, started)
    _log(f"fixed session={session_id} model={model} {rep.summary()} -> {after.summary() if after else 'n/a'}")
    return fixed


def register(ctx) -> None:
    ctx.register_hook("transform_llm_output", transform_llm_output)
