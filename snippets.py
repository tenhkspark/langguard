"""配線の雛形（`langguard.py snippet <対象>` が使う）。"""

LITELLM = """# LiteLLM（ゲートウェイ）の入口フックとして使う
# 1) このディレクトリをゲートウェイの近くに置き、ゲートウェイ側に薄い包みを作る
# 既に同名のファイルがある場合は中身を確認してから置き換える（上書きされる）
cat > langguard_hook.py <<'PY'
import os, sys
HOME = os.environ.get("LANGGUARD_HOME") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "langguard")
sys.path.insert(0, HOME)
from litellm_hook import proxy_handler_instance  # noqa: F401
PY
# 2) ゲートウェイの config.yaml
#   litellm_settings:
#     callbacks:
#       - langguard_hook.proxy_handler_instance
# 3) 反映（launchd の例）
#   launchctl kickstart -k gui/$(id -u)/<ゲートウェイのジョブ名>
# 確認: ログに [langguard] injected が出る／同じ往復の prompt_tokens が増える
"""

OPENAI = """# OpenAI 互換のサーバ（vLLM / SGLang / 各社API）に system で1行足す
# 差し込む文は `python3 langguard.py prompt` で出る。
curl -s http://127.0.0.1:8000/v1/chat/completions \\
  -H 'Content-Type: application/json' \\
  -d '{"model":"<モデル名>","messages":[
        {"role":"system","content":"<langguard.py prompt の出力>"},
        {"role":"user","content":"こんにちは"}]}'
"""

PYTHON = """# Python から（サーバ側のフックを書く場合）
import sys
sys.path.insert(0, "path/to/langguard")
from langguard import SYSTEM_LINE, inject_language_line, check

# 依頼を送る直前に1行足す（同じ文なので prompt prefix は決定的＝KVキャッシュは効く）
inject_language_line(payload, SYSTEM_LINE)

# 返答を検査する
rep = check(answer)
if rep.verdict == "FAIL":
    print(rep.summary())        # 人が見る用。機械可読は rep.to_dict()
"""

GIT_HOOK = """#!/bin/sh
# コミット前に日本語の文書だけ検査する（.git/hooks/pre-commit）
# ステージされた .md/.txt を検査して、FAIL があればコミットを止める
files=$(git diff --cached --name-only --diff-filter=ACM | grep -E '\\.(md|txt)$' || true)
[ -z "$files" ] && exit 0
python3 path/to/langguard/langguard.py check $files --quiet || {
  echo "日本語の文書に他言語の字体・語が混ざっています（langguard）" >&2
  exit 1
}
"""

HERMES = """# AI エージェントの席（Hermes など、system を持つハーネス）
# その席の system プロンプト（Hermes なら SOUL.md など、system として読まれる場所）に次の1行を足す。
# 注意: AGENTS.md / CLAUDE.md などのルールファイルに書いても、生成の言語は変わらない（実測）。
# 席のセッションにだけ効く。全ハーネスに効かせたいならゲートウェイの入口フック（snippet litellm）。
"""


CI = """# GitHub Actions（リポジトリの .github/workflows/langguard.yml）
# リポジトリ全体の日本語の文書を検査し、不合格があればジョブを失敗させる。
# langguard はタグで固定して取る（更新は手で）。
name: 日本語の表記
on: [push, pull_request]
jobs:
  langguard:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: langguard
        env:
          # 較正した語は既定で ~/.hermes/... にあり CI には無い。
          # リポジトリにプロファイルを置いた場合だけ、そのパスを指す（例: .langguard-profile）。
          LANGGUARD_PROFILE: ""
        run: |
          git clone --depth 1 --branch v0.3.0 https://github.com/tenhkspark/langguard.git /tmp/langguard
          python3 /tmp/langguard/langguard.py check . --quiet
"""

CLIENT = """# クライアント側の出口（非ストリーミング）。Hermes が無い時の自動化。
# 応答を検査し、不合格なら入口の1行を足して1回だけ言い直させる。
from langguard import SYSTEM_LINE, check

def ask(client, model, messages, **kw):
    resp = client.chat.completions.create(model=model, messages=messages, stream=False, **kw)
    text = resp.choices[0].message.content or ""
    if check(text).verdict != "FAIL":
        return text
    retry = [{"role": "system", "content": SYSTEM_LINE}] + list(messages)
    resp = client.chat.completions.create(model=model, messages=retry, stream=False, **kw)
    return resp.choices[0].message.content or text
"""

SNIPPETS = {
    "litellm": LITELLM,
    "openai": OPENAI,
    "python": PYTHON,
    "git-hook": GIT_HOOK,
    "hermes": HERMES,
    "ci": CI,
    "client": CLIENT,
}
