# AGENTS.md — このリポジトリを使う AI エージェントへの指示

あなた（AI エージェント）は、利用者の日本語の出力から**中国語の語と簡体字の混入**を減らすためにこのリポジトリを使う（英語・韓国語は対象外）。利用者は日本語で書く人で、指示も日本語で来る前提。

用語: **入口**＝生成の前に system プロンプトへ1行足すこと。**出口**＝生成されたテキストを検査し、必要なら直すこと。**数字の正本は `README.md`**（性能・検出感度・動く環境）。ここには写さない。

## 読む順と忠実さ（最初にこれを守る）

**端折って読むと失敗する。** このリポジトリは小さく、全部読んでも数分。指示を受けたら、まず次を順に読む（README の一部だけ、コードの一部だけで始めない）。

1. `README.md` — 何をする道具か、どこに何を入れるか（a/b/c）、性能と検出感度の実測。
2. `AGENTS.md`（この文書）— 手順、判定の読み方、禁止事項。
3. `BENCH.md` — 実測のベンチと再現手順（数字の期待値）。
4. `CHANGELOG.md` — どの版で何が変わったか（古い記事との食い違いをここで解く）。
5. `langguard.py --help` と各サブコマンドの `--help` — 実際の引数（README の表より厳密）。
6. `snippets.py`（雛形の中身）、`litellm_hook.py`、`hermes_plugin/__init__.py`、`tests/` — 振る舞いの正本。

読んだら、**できるだけ忠実に再現する**。

- コマンド、環境変数の名前、ファイルの置き方、終了コードは、この文書と README のとおりに使う。独自の名前に言い換えない。
- 変える必要がある時は、**変えた理由と差分を先に書き、報告にも残す**（例: 「LiteLLM が無いので `snippet openai` を使い、system に1行足した」）。
- 数字で確かめる（`prompt_tokens` の増分、`bench.py --assert`、`check` の件数）。確かめずに「入れた」と報告しない。

**環境の違いは柔軟かつ合理的に吸収する。** このリポジトリの実測は1台の機械（Apple Silicon の Mac）のもの。Spark でも、他の GPU でも、GPU 無しでも動くが、次の5点を最初に判定して、合う雛形と経路を選ぶ。

1. **入口の形**: OpenAI 互換のゲートウェイ（LiteLLM など）があるか → `snippet litellm`。無ければモデルサーバ直か、クライアントの system に1行（`snippet openai` / `snippet python`）。
2. **ハーネス**: Hermes か、それ以外か。出口の自動化（書き換え）は Hermes の `transform_llm_output` だけ。他は `check` を CI / pre-commit / チケット処理に入れる。
3. **Python**: 3.9 以上か。標準ライブラリだけなので、追加の依存は要らない。
4. **置き場所**: クローンした場所を `LANGGUARD_HOME` で指す（README の雛形はこの変数を使う）。絶対パスを各所に直書きしない。
5. **chat template**: 末尾の system を受け付けるか。受け付けない（一部の Qwen / Llama 系）なら `LANGGUARD_TAIL` を使わない。まず1往復で確認する。

環境ごとの性能差（トークナイザ、生成速度、GPU）は **推測で埋めず、その環境で1回測る**（`bench.py` と、同じ1往復の `prompt_tokens`）。測れない時は「未測」と報告に書く。

判断に迷って止まる時は、**利用者に1つだけ具体的に聞く**（例: 「ゲートウェイは LiteLLM ですか。モデルサーバはどこですか」）。勝手に別の道具（別の言語判定ライブラリ等）を足して代替しない。

## 最初にやること

```bash
python3 langguard.py table                  # 字表が読めること（約2,400字）
python3 -m unittest discover -s tests -v    # テスト一式（63件）
python3 langguard.py text "わたしは入口で检查します。这个问题很重要。"   # 不合格（終了コード1が期待値。0なら何かおかしい）
python3 bench.py --assert                   # 使っている時の速度（遅くなっていない）
```

## 適用手順（この順で）

1. **入口**: 利用者の構成に合う雛形を使う。
   - OpenAI 互換のゲートウェイ（LiteLLM など）がある → `snippet litellm`（`callbacks` に `langguard_hook.proxy_handler_instance`）
   - モデルサーバを直に叩いている → `snippet openai`（system メッセージに1行）
   - Python から送っている → `snippet python`（`inject_language_line(payload)`）
   - エージェント自身の席 → `snippet hermes`（その席の system プロンプトに1行）
   - 長い文脈（数万トークン以上）では `LANGGUARD_TAIL=1` も検討。ただし**末尾の system を利用者の発言のように表示するクライアントがある**（実測: Hermes のデスクトップで、足した末尾行が利用者の発言として見えた）。受け付けないテンプレートもある。入れる前に、画面に余計な行が出ないことと、1往復が通ることを確かめる。
2. **反映と確認**: フックを足したらゲートウェイを再起動し、**同じターミナル呼び出しの中で** `/v1/models` の200を待つ（待機をターンをまたぐと次の生成が落ちる）。再起動は短く、利用者の生成中を避ける（長い生成を抱えていると切れる）。確認は入口を入れる前と同じ1往復で `prompt_tokens` を比べる。差がゼロならフックは読まれていない。`/v1/models` が200でも本文が返るとは限らないので、1往復で本文も見る。
3. **中国語が多く出るモデルなら、次の節（較正）を行う**。語はモデルごとに違うので、一般の語表だけでは足りない。
4. **出口**: 生成物を検査する。
   ```bash
   python3 langguard.py check <path> --quiet          # 不合格があれば終了コード1
   python3 langguard.py check <path> --json           # 機械可読
   ```
   `--json` の形（`verdict`=判定、`hits`=ヒット件数、`cjk`=漢字の数、`simplified`=簡体字、`words`=中国語の語）:
   ```json
   {
     "docs/note.md": {
       "verdict": "FAIL",
       "hits": 3,
       "cjk": 120,
       "simplified": [{"char": "检", "line": 4, "context": "…检查します…"}],
       "words": [{"word": "这个", "line": 4, "context": "…这个问题…"}]
     }
   }
   ```
5. **直す**: 不合格の箇所を利用者の日本語に直す（`context` の行を見る）。Hermes では `hermes_plugin/` が自動で直す（不合格の時だけ）。直したらもう一度 `check`。

## 中国語が多く出るモデルの環境（Qwen4 など）

実出力を見本にして、その環境のプロファイルを作る。判断は数字で行う。

1. **入口を先に配線する**（上の手順1）。以降に集める見本が「入口ありの実際の出力」になり、較正の対象が現実と合う。
2. **見本を集める**: 直近の返答20〜50本を1本ずつ空行で区切って `samples/` に保存し、`python3 langguard.py check samples/ --quiet`。不合格・注意・合格の数を控える（before）。
3. **候補を出す（下見）**: `python3 langguard.py calibrate samples/`。何も書き換えない。候補が**日本語の語でない**ことを目で確かめる。
4. **適用して前後を測る**: `python3 langguard.py calibrate samples/ --profile /tmp/test-profile.txt --apply`。まずテスト用のプロファイルに書く。`前` と `後` の数が出る。
5. **ホールドアウトで確かめる**: 見本に使わなかった返答を `holdout/` に置き、`python3 langguard.py check holdout/ --quiet --profile /tmp/test-profile.txt`。注意→不合格は成功、逆は効きすぎ。
6. **正常な日本語を壊していないか確かめる**: その人の日本語の文書と、このリポジトリ（`python3 langguard.py check . --quiet`。**見本の `samples/` と `holdout/` は中国語を含むので外す**）で新しい不合格が出ないこと。出たら `profile allow-word <語>` で外す。
7. **本番に移す**: 良ければ `profile add-word` で既定のプロファイル（`~/.hermes/langguard-profile.txt`）に足す。
8. **出口を配線する**: `check` を pre-commit か CI に入れる（`snippet git-hook`）。Hermes なら `hermes_plugin/` をリンクして `plugins.enabled` に `langguard`。
9. **報告する**: before/after の数、足した語、ホールドアウトの結果、残った限界（例: 繁体字は非対応）を並べる。語を足した理由は「その環境の実出力に N 回出た」で示す。

守ること:

- **見本を見ずに語を足さない**。`tune` / `calibrate` の候補は、混入のあった行からしか出ない（正常な日本語からは出ない）。
- **`--apply` を本番プロファイルに直接使わない**。まず `--profile /tmp/test-profile.txt` で試し、ホールドアウトで良ければ本番に足す。
- プロファイルは**10語以下**を目安にする。増えすぎたら、そのモデルは日本語に向いていない（入口と出口の検査だけにして、指揮官は別のモデルにする）。
- 語ではなく字形の問題（簡体字）は、語を足さなくても字表が見つける。`profile add-char` より先に `check` の結果を見る。

## 判定の読み方

- `PASS` — 生成物に手を加えない。
- `WARN` — 弱い証拠だけ（引用「」の中の語、簡体字1〜2字、日本語の複合語に埋もれる語）。**必ず人が見る前提**。勝手に大量の書き換えをしない。
- `FAIL` — 引用の外に強い中国語の語が1つ出た時点、弱い証拠が `--fail-hits`（既定3）以上、または長文で証拠の密度が1%以上。直す対象。
- 表示の「強さ」は、引用の外の強い語=3、弱い語・簡体字=1、引用の中=0の目安。
- コードブロックは既定で走査しない。日本語の引用 `「」『』` の中は証拠に数えない。引用を丸ごと外すなら `--ignore-quoted`（`check` と `text`）。
- 無監視のモデル（ゲートウェイを通らない外部のチャットや API）の出力は入口が効かない。`pbpaste | python3 langguard.py text` か `check` で必ず検査する。

## 調整（誤検出が出た時）

1. まず `--extra-shared <ファイル>` で、誤検出する字を除外する（1行1字）。
2. 恒久修正は `data/simplified_only.txt` と `rebuild_data.py` の `JA_EXCEPTIONS`（日本語でも使う常用外字）。足したら `python3 rebuild_data.py` で再生成し、`tests/` を通す。
3. 閾値は `--fail-hits`（既定3）・`--fail-ratio`（既定0.01）・`--min-cjk`（既定100）。**短い文で閾値を下げない**（引用の誤爆が増える）。
4. 環境の語は、見本から `calibrate` で足す（上の節）。

## 速度の回帰防止

- 変更したら `python3 bench.py --assert` を回す（限界は実測の5〜20倍）。
- **単体呼び出し（`check`）が遅くなる変更は入れない。** 速くしてよいのは一括走査（並列）と早期退出だけ。
- 数字は README の「性能」「検出感度」を読む（ここに写さない）。

## Hermes Agent では出口もフックで置ける

`hermes_plugin/` は `transform_llm_output`（hold_stream なし）で、ターン最後に1回だけ返答を走査し、不合格なら直した本文に置き換える。短い返答は全体、長文・コード混じりは混入した行だけを直して貼り戻す（行番号を保つため、langguard のコード除去は改行を残す）。有効化は `ln -s "$PWD/hermes_plugin" ~/.hermes/plugins/langguard` → `hermes config set plugins.enabled '[...,"langguard"]'`。CLI の一発実行（`hermes chat -q`）はこのフックを通らないので、動作確認は desktop か gateway のセッションで行う。

## Hermes が無い環境では（出口）

自動の書き換えは無いが、検査は置ける。確実さの順に: **CI**（`snippet ci`）→ **pre-commit**（`snippet git-hook`）→ **クライアントのラッパ**（`snippet client`、非ストリーミングのみ）→ **定期の一括走査** → 手で `text --fail-on warn`。`FAIL` は CI かコミットで止め、`WARN` は人に渡す。入口（a）は Hermes 無しでも必ず入れる。

## やってはいけないこと

- **アプリ側のルールファイル（`AGENTS.md`、`CLAUDE.md`、リポジトリの README など）に「日本語で書け」と書くだけで済ませない。** 実測では、それだけでは出力の言語は変わらなかった。効かせるのは system プロンプトか入口のフック。
- **応答全体をバッファしてから検査する post-call ゲートを足さない。** ストリーミングが死ぬ（実測: 最初のトークンまで 0.17 秒 → 0.81 秒）。
- **字表に共用字を足さない。** 日本語でも使う字（字・使・者・本・会）を入れると誤検出が増える。
- **語のヒットと字のヒットを二重に数えない。**
- 利用者の文章を勝手に大量に書き換えない。`WARN` は提示して判断を仰ぐ。

## 内部の地図

- `langguard.py` — 検査の本体（`check`）、入口の差し込み（`inject_language_line`/`SYSTEM_LINE`）、CLI、較正（`calibrate`）。
- `litellm_hook.py` — LiteLLM の pre-call フック（薄い包み）。`hermes_plugin/` — Hermes の出口（書き換え）。
- `bench.py` — 速度の実測と回帰防止。`snippets.py` — 雛形。
- `data/simplified_only.txt` — 字表。`rebuild_data.py` — 字表の再生成（要ネットワーク）。
- `tests/` — テスト一式（63件）。触ったら必ず通す。

## 検証の合格条件

- `python3 -m unittest discover -s tests` が全部通る。
- `python3 bench.py --assert` が通る（遅くなっていない）。
- 入口を入れた構成では、同じ1往復の `prompt_tokens` が増え、ログに `[langguard] injected` が出る。
- 手元の日本語の文書で `check` を回して、不合格が「本当に他言語が混ざっている箇所」だけであること（引用が多い文書なら `--ignore-quoted`）。
- 較正した場合は、ホールドアウトの不合格が増え、正常な日本語の不合格が増えていないこと。
