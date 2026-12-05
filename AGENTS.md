# AGENTS.md — このリポジトリを使う AI エージェントへの指示

あなた（AI エージェント）は、利用者の日本語の出力から**中国語の語と簡体字の混入**を減らすためにこのリポジトリを使う（英語・韓国語は対象外）。利用者は日本語で書く人で、指示も日本語で来る前提。

用語: **入口**＝生成の前に system プロンプトへ1行足すこと。**出口**＝生成されたテキストを検査し、必要なら直すこと。**数字の正本は `README.md` と `BENCH.md`**（性能・検出感度・実測）。ここには写さない。

## 0. 読み方（端折らない）

**必読（この順、数分）**: この文書 → `README.md`（何をする道具か、a/b/c、限界）→ `python3 langguard.py --help` と `check`/`calibrate`/`profile`/`snippet` の `--help`（引数の正本）。

**Qwen4 の依頼なら、先に `qwen4/README.md`（Qwen4 パック）を読む。** プロファイルと検証が較正済みで、既定の3点では足りない前提が書いてある。

**参照（必要になった時）**: `BENCH.md`（期待する数字）、`CHANGELOG.md`（版の違い）、`snippets.py`・`litellm_hook.py`・`hermes_plugin/__init__.py`・`tests/`（振る舞いの正本）。

- **読んだ証拠を残す**: 作業を始める前に、報告へ1行で書く（例: 「README: a/b/c、`--min-cjk`既定100。`--help`: calibrate は `--apply`/`--profile`。AGENTS: 入口→較正→出口の順」）。書けないなら、まだ読んでいない。
- 読む前に手を動かさない。**配線は「2. 適用手順」に来てから**。README の実例をそのまま自分の環境に貼らない（環境の判定が先）。
- 文書・`--help`・コードが食い違ったら、**コードと `--help` を採る**。食い違いは報告に書く（例: 「`--min-cjk` のヘルプが20、定数は100」）。
- できるだけ忠実に再現する。コマンド・環境変数名・置き方・終了コードは本文どおり。変える時は**理由と差分を先に書き、報告にも残す**。
- 数字で確かめる（`prompt_tokens` の増分、`bench.py --assert`、`check` の件数）。確かめずに「入れた」と報告しない。

**環境差は柔軟に吸収する。** 実測は1台の機械（Apple Silicon の Mac）のもの。Spark・他の GPU・GPU 無しでも動く。次の5点を先に判定する。

1. **入口の形**: LiteLLM か、それ以外の OpenAI 互換サーバ（vLLM / SGLang / llama.cpp / クラウド）か、直叩きか。
   - LiteLLM → `snippet litellm`（`litellm_settings.callbacks`）
   - LiteLLM 以外 → **`litellm_settings` を触らない**。`python3 langguard.py prompt` の1行を system に入れる（`snippet openai` / `snippet python`）
2. **ハーネス**: Hermes か。出口の自動書き換えは Hermes の `transform_llm_output` だけ。他は `check` を CI / pre-commit / ラッパに入れる。
3. **Python**: `python3 -V` が 3.9 以上か（標準ライブラリだけ。追加依存なし）。3.8 以下なら別の python3 を探す。
4. **置き場所**: クローンした場所を `LANGGUARD_HOME` で指す（雛形はこの変数を使う）。絶対パスを直書きしない。
5. **chat template**: 末尾の system を受け付けるか。受け付けない（一部の Qwen / Llama 系）なら `LANGGUARD_TAIL` を使わない。`LANGGUARD_TAIL` は**ゲートウェイのプロセスの環境変数**（エージェントのシェルに export しても効かない）。

環境ごとの性能（トークナイザ、生成速度、GPU）は**推測で埋めず、その環境で1回測る**。測れない時は「未測」と書く。

## 1. 最初にやること（リポジトリのルートで）

```bash
python3 langguard.py table                  # 字表が読めること（約2,400字）
python3 -m unittest discover -s tests -v    # テスト一式（77件）
python3 langguard.py text "わたしは入口で检查します。这个问题很重要。"   # 終了コード1が期待値（0なら何かおかしい）
python3 bench.py --assert                   # 速度の限界検査（通らなくても、まず変更前後を比べる）
```

- 「ファイルが無い」「字表が読めない」は環境の問題（クローンの場所、`python3` の版）。分けて報告する。
- 終了コードは `0`=合格、`1`=不合格（`--fail-on warn` なら注意も）、`2`=使い方の誤り・見本なし。

## 2. 適用手順（通常はここで終わる）

1. **入口**: 上の判定に合う雛形を使う。長い文脈（数万トークン）では `LANGGUARD_TAIL=1` を検討。ただし**末尾の system を利用者の発言のように表示するクライアントがある**（実測: Hermes デスクトップ）。入れる前に画面を確かめ、不要なら切る。
2. **退避**: 設定を触る前に `cp <config> <config>.bak-YYYYMMDD`。
3. **反映**: ゲートウェイを再起動。**短く、利用者の生成中を避ける**（長い生成を抱えていると切れる）。**同じターミナル呼び出しの中で** `/v1/models` の200を待つ（待機をターンをまたぐと次の生成が落ちる）。200が返らない・プロセスが上がらない時は `.bak` を戻して再起動（ロールバック）。設定の import 失敗はゲートウェイが上がらない原因になる。
4. **確認**: 入口を入れる前と同じ1往復で `prompt_tokens` を比べ（差がゼロならフックは読まれていない）、本文も見る（200でも本文が返るとは限らない）。注入の記録は**ゲートウェイの標準出力**（`[langguard] injected ...`）。
5. **出口**: 生成物を検査する。

   ```bash
   python3 langguard.py check <path> --quiet                  # 不合格があれば終了コード1
   python3 langguard.py check <path> --json                   # 機械可読
   python3 langguard.py check . --exclude samples --exclude holdout --quiet   # 見本を外す
   ```

   `--json` の形（`verdict`=判定、`hits`=ヒット件数、`cjk`=漢字の数（清浄な文では `null`＝数えていない）、`simplified`、`words`）:

   ```json
   {"docs/note.md": {"verdict": "FAIL", "hits": 3, "cjk": 120,
     "simplified": [{"char": "检", "line": 4, "context": "…检查します…"}],
     "words": [{"word": "这个", "line": 4, "context": "…这个问题…"}]}}
   ```

6. **直す**: 不合格の箇所を利用者の日本語に直す（`context` の行を見る）。**書き換える前にバックアップ**（git の作業ツリーなら commit か stash）。Hermes では `hermes_plugin/` が自動で直す（不合格の時だけ）。

## 3. 中国語が多く出るモデルの環境（Qwen4・GLM など）— 追加の較正

**Qwen4（Qwen4-35B-A3B など）なら、先に「Qwen4 パック」を読む**: `qwen4/README.md` → `docs/qwen4-35b.md`。パックは較正済みのプロファイル（`qwen4/profile.conf`、10語＋`fail_hits 1`）と自己検査（`bash qwen4/verify.sh`）を配る。以下の手順は、パックに無いモデル・環境で一から較正する時のもの。

通常の適用（2）と**別の追加手順**（両方やると二重配線になるので、出口はどちらか一度だけ）。判断は数字で行う。

1. **入口を先に配線する**（2-1〜2-4）。配線後に**新しい会話で10〜20往復**を取り、その中から見本を選ぶ。配線前のログだけでは、実際の分布とずれる。
2. **見本を集める**: `samples/` に `.md` か `.txt`。1本＝空行区切り（返答の中の空行は、その時点で別の見本になる）。20〜50本。1回しか出ない語も拾うなら `--min-count 1`。
   - **秘密・個人情報を含む返答は入れない。** `samples/` と `holdout/` はコミットしない（`.gitignore` か、リポジトリの外に置く）。
   - `python3 langguard.py check samples/ --quiet` で before を取る。**「追加候補はありません」は未完了ではない**（既に拾えている）。候補ゼロでもホールドアウトの確認までは行う。
3. **候補を出す（下見）**: `python3 langguard.py calibrate samples/`。何も書き換えない。候補が日本語の語でないことを目で確かめる。
4. **練習用プロファイルに適用**: `python3 langguard.py calibrate samples/ --profile /tmp/test-profile.txt --apply`。**本番プロファイルに直接書かない**。
5. **ホールドアウト**: 見本に使っていない返答を `holdout/` に10本以上。`python3 langguard.py check holdout/ --quiet --profile /tmp/test-profile.txt`。
   - 注意→不合格、または不合格が増える＝検出が強くなった（成功）。
   - 増えない・holdout が空・候補ゼロ → 見本を増やして3に戻る。それでも駄目なら人に聞く。
6. **正常な日本語を壊していないか**: 対象を明示して検査する（`check <その人の文書> --exclude samples --exclude holdout --quiet`）。新しい不合格が出たら `profile allow-word <語> --path /tmp/test-profile.txt` で外す。
7. **本番へ**: 良ければ `profile add-word <語> --path ~/.hermes/langguard-profile.txt`（`--path` を必ず書く。既定はここ）。
8. **出口を配線する**（どれか1つ、確実さの順）: CI（`snippet ci`）→ pre-commit（`snippet git-hook`）→ ラッパ（`snippet client`、非ストリーミング）→ 定期走査。Hermes ならプラグイン（下の節）。
   - CI では較正した語が届かない（プロファイルは `~/.hermes/...`）。必要ならプロファイルをリポジトリに置き、CI で `LANGGUARD_PROFILE` をそのパスに設定する。
9. **報告する**: before/after の数、足した語（と根拠の出現回数）、ホールドアウトの結果、残った限界（繁体字は非対応、薄い混入は注意止まり）。

守ること:

- **見本を見ずに語を足さない**（`tune`/`calibrate` の候補は混入の行からしか出ない）。
- **プロファイルは10語以下**を目安。増えすぎたら、そのモデルを日本語の主力にしない（入口と出口の検査だけにして、日本語の用途は別のモデルに任せる）。
- 字形の問題（簡体字）は語を足さずに字表が見つける。`profile add-char` より先に `check` の結果を見る。
- **Qwen4-35B-A3B は Qwen4 パック。** `qwen4/profile.conf`（10語＋`fail_hits 1`）を指す。既定3点では1字の簡体字がWARN止まりで、HermesプラグインはFAILしか直さない。1字を `word` として足さない。思考は high/xhigh でも可、`max_tokens` は4096以上（コード・長文は8192以上、1800では本文が空）。実測と限界は `docs/qwen4-35b.md`。

### Qwen4 パック（Qwen4 の時に間違えないための規則）

Qwen4 の依頼では、次を守る。

- 最初に `qwen4/README.md` と `docs/qwen4-35b.md` を読み、`bash qwen4/verify.sh` が通ることを確かめる。
- **strict はプロファイル由来**: `qwen4/profile.conf` に `fail_hits 1` が入っている。`LANGGUARD_FAIL_HITS` は不要（あれば優先）。strict なしで「直った」と報告しない（1字は WARN のまま）。
- **1字の簡体字を語として足さない**。字表が見つける。語を足すのは2字以上の中国語の語だけ（二重計上を避ける）。
- **本番プロファイルは全モデル共有**: `~/.hermes/langguard-profile.txt` に入れると、同じゲートウェイの全モデルが strict になる。入れる前にユーザーに確認する。CLI/CI は `LANGGUARD_PROFILE` で影響を限定できる。
- **反映の違い**: プロファイル変更は即時（プラグインは毎回読む）。langguard 本体のコード変更はゲートウェイ再起動。
- **思考設定**: high/xhigh で使うなら `max_tokens` 4096以上（コード・長文は8192以上。1800では本文が空、実測19/300）。off/low は速度優先のとき。公式は `off` / `low` / `high`（既定）/ `xhigh` の4つ。
- **報告に限界を書く**: 繁体字は対象外、コードブロックは既定で走査しない、12字未満はプラグインが触らない。

## 4. 判定の読み方

- `PASS` — 何もしない。
- `WARN` — 弱い証拠だけ（引用の中の語、簡体字1〜2字、日本語の複合語に埋もれる語）。**人が見る前提**。勝手に大量の書き換えをしない。
- `FAIL` — 引用の外に強い中国語の語が1つ、弱い証拠が `--fail-hits`（既定3）以上、または長文で密度1%以上。直す対象。
- 強さの目安: 引用の外の強い語=3、弱い語・簡体字=1、引用の中=0。
- コードブロックは既定で走査しない。引用 `「」『』` は数えない。外すなら `--ignore-quoted`（`check`/`text`）。
- ゲートウェイを通らない出力（外部チャット・API）は入口が効かない。`pbpaste | python3 langguard.py text --fail-on warn`（Windows は `Get-Clipboard | python ...`）か `check` で必ず検査する。

## 5. 調整（誤検出が出た時）

1. `--extra-shared <ファイル>` で誤検出する字を除外（1行1字）。
2. 恒久修正は `data/simplified_only.txt` と `rebuild_data.py` の `JA_EXCEPTIONS`。足したら `python3 rebuild_data.py` で再生成し `tests/` を通す。
3. 閾値は `--fail-hits`（3）・`--fail-ratio`（0.01）・`--min-cjk`（100）。**短い文で下げない**。
4. 環境の語は見本から `calibrate` で足す（3の節）。

## 6. 速度

- 変更したら `python3 bench.py --assert`。**遅い機械では絶対値が大きい**ので、失敗＝壊れていると即断せず、**変更前後を同じ機械で比べる**。
- **単体呼び出し（`check`）が遅くなる変更は入れない**。速くしてよいのは一括走査と早期退出だけ。
- 数字は README の「性能」「検出感度」と BENCH.md を読む（ここに写さない）。

## 7. Hermes の出口（プラグイン）

`hermes_plugin/` は `transform_llm_output`（hold_stream なし）で、ターン最後に1回だけ返答を走査し、不合格なら直した本文に置き換える（保存もその文）。短い返答は全体、長文・コード混じりは混入した行だけ（最大8行）。

```bash
mkdir -p ~/.hermes/plugins
ln -s "$PWD/hermes_plugin" ~/.hermes/plugins/langguard
hermes plugins enable langguard      # 既存の plugins.enabled は hermes が読んで足す
hermes plugins list | grep langguard
```

- **有効化の前に**: `curl -s -o /dev/null -w "%{http_code}\n" "${LANGGUARD_REPAIR_BASE:-http://127.0.0.1:4000/v1}/models"` が200か。**不合格の返答本文はこの URL に送られる**（既定はローカル）。外部に送らない。
- 失敗時は元の文をそのまま返す（遅くなるだけで壊れない）。`LANGGUARD_PLUGIN_SKIP=1` で止まる。
- CLI の一発実行（`hermes chat -q`）はこのフックを通らない。動作確認は desktop か gateway のセッションで。

## 8. Hermes が無い環境（出口）

自動書き換えは無いが、検査は置ける。確実さの順: **CI**（`snippet ci`）→ **pre-commit**（`snippet git-hook`）→ **ラッパ**（`snippet client`、`stream=False` 必須）→ **定期走査** → 手で `text --fail-on warn`。`FAIL` は CI かコミットで止め、`WARN` は人に渡す。入口（a）は Hermes 無しでも必ず入れる。

- Windows: `ln -s` の代わりにコピー、`/tmp` の代わりに `%TEMP%`、`pbpaste` の代わりに `Get-Clipboard`。検査自体は動く（配線の手順だけ読み替える）。

## 9. 人の判断が要る操作（先に聞く）

次は**実行する前に**利用者へ1つだけ具体的に聞く: ゲートウェイの再起動／本番プロファイルへの追加（Qwen4 の strict は全モデルに影響）／プラグインの有効化／CI への追加／利用者の文書の一括書き換え／LiteLLM の設定変更。

## 10. やってはいけないこと

- ルールファイル（`AGENTS.md`、`CLAUDE.md` 等）に「日本語で書け」と足すだけで済ませない（実測: それだけでは変わらない）。効かせるのは system か入口のフック。
- 応答全体をバッファする post-call ゲートを足さない（ストリーミングが死ぬ。実測 0.17秒→0.81秒）。
- 字表に共用字を足さない（字・使・者・本・会 など）。語と字を二重に数えない。
- 利用者の文章を勝手に大量に書き換えない。`WARN` は提示して判断を仰ぐ。
- 見本に秘密・個人情報を入れない。`samples/`・`holdout/` をコミットしない。

## 11. 内部の地図

- `langguard.py` — `check`、入口（`inject_language_line`/`SYSTEM_LINE`）、CLI、`calibrate`。
- `litellm_hook.py` — LiteLLM の pre-call。`hermes_plugin/` — Hermes の出口。
- `qwen4/` — Qwen4 パック（`profile.conf`・`verify.sh`・`fixtures/`・`README.md`）。
- `bench.py` — 速度。`snippets.py` — 雛形。`data/simplified_only.txt` — 字表。`rebuild_data.py` — 再生成（要ネットワーク）。
- `tests/` — 77件。触ったら必ず通す。

## 12. 検証の合格条件

- `python3 -m unittest discover -s tests` が全部通る。`python3 bench.py --assert` が通る（遅くなっていない）。
- 入口: 同じ1往復の `prompt_tokens` が増え、本文が返り、ゲートウェイのログに `[langguard] injected` が出る。
- 出口: 手元の日本語文書で、不合格が「本当に他言語が混ざっている箇所」だけ（引用が多いなら `--ignore-quoted`）。
- 較正: ホールドアウトで検出が強くなり、正常な日本語の不合格が増えていない。
- Qwen4 を触ったら `bash qwen4/verify.sh` が通る。
- 報告に「読んだ証拠」の1行と、環境の判定（5点）と、変えた差分（あれば）が入っている。
