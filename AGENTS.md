# AGENTS.md — このリポジトリを使う AI エージェントへの指示

あなた（AI エージェント）は、利用者の日本語の出力から**中国語の語と簡体字の混入**を減らすためにこのリポジトリを使う（英語・韓国語の混入は対象外）。利用者は日本語で書く人で、指示も日本語で来る前提。

用語: **入口**＝生成の前に system プロンプトへ1行足すこと。**出口**＝生成されたテキストを検査すること。

## 最初にやること

```bash
python3 langguard.py prompt                # 入口に差し込む system 行（これが本体）
python3 langguard.py snippet               # 組み込みの雛形の一覧
python3 -m unittest discover -s tests -v   # テスト一式（57件）が通ることの確認
```

`langguard.py prompt` の1行が「入口」の本体。これを利用者のリクエストの system に足すのが最短の一手。検査（`check`）はその次の安全網で、入口の代わりにはならない。

## 適用手順（この順で）

1. **入口**: 利用者の構成に合う雛形を使う。
   - OpenAI 互換のゲートウェイ（LiteLLM など）がある → `snippet litellm`（`callbacks` に `langguard_hook.proxy_handler_instance`）
   - モデルサーバを直に叩いている → `snippet openai`（system メッセージに1行）
   - Python から送っている → `snippet python`（`inject_language_line(payload)`）
   - エージェント自身の席 → `snippet hermes`（その席の system プロンプトに1行）
   - 文脈が長い利用者（数万トークン以上）では `LANGGUARD_TAIL=1` も入れる。先頭の1行だけでは薄まる（実測: 非常に長い文脈では、先頭行があっても中国語が混ざることがある）。末尾の system を受け付けないテンプレートがあるので、まず1往復で通ることを確かめる。
2. **反映と確認**: フックを足したらゲートウェイを再起動し、**同じターミナル呼び出しの中で** `/v1/models` の200を待つ（利用者のエージェントがそのゲートウェイを自分のモデル経路に使っている場合、待機をターンをまたぐ形にすると次の生成が落ちる）。確認は、**入口を入れる前と同じ1往復**で `prompt_tokens` を比べる。差がゼロならフックは読まれていない。
3. **出口**: 生成物を検査する。
   ```bash
   python3 langguard.py check <path> --quiet          # 不合格があれば終了コード1
   python3 langguard.py check <path> --json           # 機械可読
   ```
   `--json` の形（キーの意味: `verdict`=判定、`hits`=ヒット件数、`cjk`=漢字（CJK統合漢字）の数、
   `simplified`=簡体字のヒット、`words`=中国語の語のヒット）:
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
4. **直す**: 不合格の箇所を利用者の日本語に直す（`context` に入っている行を見る）。Hermes では `hermes_plugin/` が自動で直す（不合格の時だけ）。直したらもう一度 `check`。

## 判定の読み方

- `verdict: PASS` — 生成物に手を加えない。
- `WARN` — 弱い証拠だけ（引用「」の中の語、簡体字1〜2字、日本語の複合語に埋もれる語）。**必ず人が見る前提**。勝手に大量の書き換えをしない。
- `FAIL` — 引用（「」『』）の外に中国語の語が1つ出た時点、弱い証拠が4つ以上、または長文で証拠の密度が1%以上。直す対象。
- 弱い証拠＝引用の中の語・簡体字1字・日本語の複合語に埋もれる語（許可以外 などは数えない）。表示の「強さ」は引用の外の強い語=3、弱い語/簡体字=1、引用内=0の目安。
- 無監視のモデル（ゲートウェイを通らない外部のチャットや API）の出力は、入口が効かない。`pbpaste | python3 langguard.py text` か `check` で必ず検査する。
- コードブロックは既定で走査しない。日本語の引用 `「」『』` の中は証拠に数えない（引用の原文は正当なことが多い）。引用を丸ごと外したい時は `--ignore-quoted`（`check` と `text` の両方で使える）。

## 調整（誤検出が出た時）

1. まず `--extra-shared <ファイル>` で、誤検出する字を除外する（1行1字で並べたファイルを渡す）。
2. 恒久修正は `data/simplified_only.txt` と、`rebuild_data.py` 内の例外リスト `JA_EXCEPTIONS`（日本語でも使う常用外字）。足したら `python3 rebuild_data.py` で再生成し、`tests/` を通す。
3. 閾値は `--fail-hits`（既定3）・`--fail-ratio`（既定0.01）・`--min-cjk`（既定100）。**短い文で閾値を下げない**（引用の誤爆が増える）。

## 速度の回帰防止

変更したら `python3 bench.py --assert` を回す（使っている時の速度。限界は実測の5〜20倍）。単体呼び出しが遅くなる変更は入れない。

## 検出感度（実測・README の表が正本）

清浄な段落100本で不合格0%。強い語は1語で不合格、弱い語・簡体字は1〜2点で注意、3点で不合格。薄く散る混入（1,000字あたり1箇所）は不合格60%・注意40%。自動で直るのは強い語と3点以上。薄い混入は `calibrate` で語を足す。

## 動く環境（推測を含む）

モデル・GPU機種に依存しない。検査はCPUのみ、入口はOpenAI互換APIへの1行、出口の自動化だけHermes限定。トークン増分はトークナイザ次第（実測+102、BPEなら+200〜350の見込み＝推測）。末尾systemを受け付けないテンプレートでは `LANGGUARD_TAIL` を切る。詳細は README の「動く環境」。

## 性能と置き場所（README の表が正本）

a) 入口＝ゲートウェイのpre-call（+102トークン/リクエスト、TTFT不変） / b) 出口＝`check`（CPU 1ms/ファイル） / c) 出口の自動化＝Hermesプラグイン（通常<1ms、混入時0.3〜0.5秒）。詳しい実測と「どこに何を入れるか」の表は `README.md` の「性能」「どこに何を入れるか」を読む。

## 環境ごとの調整（必ず見本から）

利用者の環境で出た返答を集め、`python3 langguard.py tune <dir>` で候補語を出し、`profile add-word` / `add-char` で足す（既定 `~/.hermes/langguard-profile.txt`）。誤検出は `profile allow-word` / `allow-char` で外す。プロファイルは CLI と Hermes の出口プラグインの両方が自動で読む。**見本を見ずに語を想像で足さない**（日本語の語を足すと誤検出が増える）。

## Hermes Agent では出口もフックで置ける

`hermes_plugin/` は Hermes の `transform_llm_output`（hold_stream なし）で、ターン最後に1回だけ返答を走査し、不合格なら直した本文に置き換える。短い返答は全体、長文・コード混じりは混入した行だけを直して貼り戻す（行番号を保つため、langguard のコード除去は改行を残す）。有効化は `ln -s "$PWD/hermes_plugin" ~/.hermes/plugins/langguard` → `hermes config set plugins.enabled '[...,"langguard"]'`。CLI の一発実行（`hermes chat -q`）はこのフックを通らないので、動作確認は desktop か gateway のセッションで行う。

## やってはいけないこと

- **アプリ側のルールファイル（`AGENTS.md`、`CLAUDE.md`、リポジトリの README など）に「日本語で書け」と書くだけで済ませない。** この道具を作った時の実測では、それだけでは出力の言語は変わらなかった。効かせるのは system プロンプトか入口のフック。
- **応答全体をバッファしてから検査する post-call ゲートを足さない。** ストリーミングが死ぬ（実測: 最初のトークンまで 0.17 秒 → 0.81 秒）。
- **字表に共用字を足さない。** 日本語でも使う字（字・使・者・本・会・没・写など）を入れると、日本語の文書を誤検出しやすくなる。足すのは「日本語の表記で使わない字」だけ。
- **語のヒットと字のヒットを二重に数えない。** 1語の混入が3件に跳ねて `FAIL` になる。
- 利用者の文章を勝手に大量に書き換えない。`WARN` は提示して判断を仰ぐ。

## 内部の地図

- `langguard.py` — 検査の本体（`check`）、入口の差し込み（`inject_language_line`/`SYSTEM_LINE`）、CLI。
- `litellm_hook.py` — LiteLLM の pre-call フック（薄い包み。ロジックは `langguard.py`）。
- `snippets.py` — 組み込みの雛形。
- `data/simplified_only.txt` — 判定に使う字表。
- `rebuild_data.py` — 字表の再生成（要ネットワーク）。
- `tests/` — テスト一式（59件。`test_plugin.py` は出口プラグインの安全装置を含む）。触ったら必ず通す。

## 検証の合格条件

- `python3 -m unittest discover -s tests` が全部通る。
- 入口を入れた構成では、同じ1往復の `prompt_tokens` が増え、ログに `[langguard] injected` が出る。
- 手元の日本語の文書で `check` を回して、`不合格` が「本当に他言語が混ざっている箇所」だけであること（引用が多い文書なら `--ignore-quoted` で確かめる）。

## 中国語が多く出るモデルの環境（Qwen4 など）でエージェントがやること

そのモデルは、日本語で答えさせても中国語の語が混ざる。**語はモデルごとに違う**ので、一般の語表だけでは足りない。次の順で、実出力を見本にして環境のプロファイルを作る。すべて実行可能なコマンドで、判断は数字で行う。

1. **現状を測る（before）**: 見本にする返答20〜50本を1本ずつ空行で区切って `samples/` に保存し、`python3 langguard.py check samples/ --quiet` を回す。不合格・注意・合格の数を控える。
2. **候補を出す（下見）**: `python3 langguard.py calibrate samples/`。何も書き換えない。候補が**日本語の語でない**ことを目で確かめる（`报告` のような簡体字か中国語の助詞を含む語だけが出る）。
3. **適用して前後を測る**: `python3 langguard.py calibrate samples/ --apply`。`前` と `後` の数と、足した語・書き込み先が出る。
4. **ホールドアウトで確かめる**: 見本に使わなかった返答を `holdout/` に置き、`python3 langguard.py check holdout/ --quiet`。不合格が増えていれば検出が強くなっている（注意→不合格は成功）。減っていれば語が効きすぎている。
5. **正常な日本語を壊していないか確かめる**: その人の日本語の文書と、このリポジトリ（`python3 langguard.py check . --quiet`）で、新しい不合格が出ないこと。出たら `profile allow-word <語>` で外す。
6. **入口と出口を配線する**: 入口は `python3 langguard.py snippet litellm`、出口は `check` を pre-commit か CI に入れる（`snippet git-hook`）。Hermes なら `hermes_plugin/` をリンクして `plugins.enabled` に `langguard`。
7. **報告する**: before/after の数、足した語、ホールドアウトの結果、残った限界（例: 繁体字は非対応）を並べる。語を足した理由は「その環境の実出力に N 回出た」で示す。

守ること:

- **見本を見ずに語を足さない**。`tune` / `calibrate` の候補は、混入のあった行からしか出ない（正常な日本語からは出ない）。
- **`--apply` を本番プロファイルに直接使わない**。まず `--profile /tmp/test-profile.txt` で試し、ホールドアウトで良ければ本番（既定 `~/.hermes/langguard-profile.txt`）に足す。
- プロファイルは**10語以下**を目安にする。増えすぎたら、そのモデルは日本語に向いていない（入口の1行と出口の検査だけにして、指揮官は別のモデルにする）。
- 語ではなく字形の問題（簡体字が混ざる）は、語を足さなくても字表が見つける。候補に字が出たら `profile add-char <字>` ではなく、まず `check` の結果を見る（字表漏れなら `rebuild_data.py` の課題）。
