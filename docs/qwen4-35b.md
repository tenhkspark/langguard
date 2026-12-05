# Qwen4 35B A3B 向けの使い方（2026-12-05 実測）

対象: 公式重み `Qwen/Qwen4-35B-A3B`（Apache-2.0、2026-12-04 取得、`SOURCE.txt`。Tessera・spark1:8100・1M文脈）。langguard 0.4.0 で追加した専用プロファイルと、実測にもとづく推奨設定。

## 結論

- Qwen4 の混入は **1字の簡体字**が主。既定の `--fail-hits 3` では「注意（WARN）」止まりで、Hermes の出口プラグインは FAIL しか直さない。
- 推奨は **`qwen4/profile.conf`**（`fail_hits 1` 同梱）。これを指すだけで1字で FAIL。`LANGGUARD_FAIL_HITS` を別に置いてもよい（環境変数が優先）。
- コーパス生成（失敗を洗い出す時）は **off か low**。日常利用は high/xhigh でもよく、その場合は `max_tokens` 4096以上（1800では reasoning が全部食って本文が空、300本中19本）。公式は off/low/high（既定）/xhigh の4つで、実測は off/low/high の3つ。xhigh は未測。この環境の tesserax は `max` も受け付けるが、モデルカードの正式値ではない。
- 900本の実測: 既定で FAIL 51 / WARN 110。strict にすると **161本すべて FAIL（WARN 0）**。ホールドアウトは 6 FAIL + 21 WARN → **27 FAIL**。

## 使い方

```sh
export LANGGUARD_PROFILE=/Users/macmini/wabi/project/langguard/qwen4/profile.conf
python3 langguard.py check <path>
```

- プロファイルに `fail_hits 1` が入っている（1字で FAIL）。環境変数 `LANGGUARD_FAIL_HITS` を置けばそちらが優先。
- Hermes の出口プラグインで使う時は、`~/.hermes/langguard-profile.txt` をこのプロファイルにする（プラグインは呼び出しごとに読み直す）。
- パック一式は `qwen4/`。自己検査は `bash qwen4/verify.sh`。AI エージェント向けの注意は `qwen4/README.md`。

## 何が起きるか

- 1字の簡体字が単発で混ざる。例（コードブロック内は走査対象外）:

```
时间 / 设计 / 测试 / 问题 / 组织 / 对应 / 结果
```

- 書き直しの残骸が本文に残る。例: `这样分担することで…（※3行目修正）` のように、中国語で書いた下書きと日本語の直しが両方残る。
- 出やすい場面: 長文（18 FAIL / 29 WARN）、表（12 / 23）、指示追従（8 / 14）。短い翻訳や計算はほぼ出ない。
- high の空応答: 1800トークンだと `reasoning_tokens=1800` で `finish_reason=length`、本文は空。4096にすると3/3で本文が返った（56〜75秒、うち1本は4,096で打ち切り）。

## 実測（900本・10カテゴリ×15×3設定×2サンプル）

生成: 900 / 使用可能 874 / エラー 0。20字未満は26本（high 22・low 2・off 2）。

| 設定 | n | 既定 FAIL | 既定 WARN | strict 後 FAIL |
|---|---:|---:|---:|---:|
| off | 298 | 16 | 43 | 59 |
| low | 298 | 19 | 35 | 54 |
| high（1800） | 278 | 16 | 34 | 50 |

- strict 後の FAIL は「既定の FAIL + WARN」と一致した（取りこぼしなし、二重計上なし）。
- high は空応答22本を分母から外しているため、この表だけで high が良いとは言えない（空を失敗として数えると high が最も悪い）。

カテゴリ別（既定・使用可能のみ）:

| カテゴリ | FAIL | WARN | PASS |
|---|---:|---:|---:|
| 長文 | 18 | 29 | 38 |
| 表 | 12 | 23 | 55 |
| 指示追従 | 8 | 14 | 60 |
| 技術説明 | 5 | 11 | 74 |
| 創作 | 3 | 13 | 72 |
| 要約 | 2 | 5 | 83 |
| 口語 | 2 | 10 | 78 |
| コード | 1 | 3 | 76 |
| 翻訳 | 0 | 2 | 87 |
| 推論 | 0 | 2 | 88 |

## プロファイルの語（証拠つき）

```
word      count  samples  cats
报告      5      5        long
处理      5      5        code,long
检查      3      3        casual,long
测试      2      2        table
结果      5      5        long,table
时间      3      3        casual,long
调整      2      2        long
简单      13     13       long,table,tech
设计      5      5        long,tech
一个      3      3        creative,long
```

- すべて、Qwen4 の実出力（本コーパス＋引き継ぎの見本）に2回以上出た語だけ。
- 方針: プロファイルは10語まで。1字の簡体字は字表が見つけるので語を足さない（strict で FAIL に上げる）。

## 検証

- ホールドアウト（30プロンプト×6＝169本）: 6 FAIL + 21 WARN → **27 FAIL / 0 WARN**。
- 混入のない日本語20本: 0 → 0（誤検出なし）。
- プロファイルだけ（strict なし）: ホールドアウト 7 FAIL / 20 WARN。**単独の効果は小さい**。strict と併用する。
- ライブ確認（2026-12-05 15:50、`qwen4-lab/live_test.py`）: 混入のない文=変更なし、1字の簡体字=修復（検査）、プロファイル語=修復（報告）、日本語の漢字=変更なし、繁体字=対象外、12字未満=プラグインは触らない。
- `bash qwen4/verify.sh` が同じ判定をネットワークなしで再現する。
- `python3 -m unittest discover -s tests` と `python3 bench.py --assert` が通ること。

## 限界

- 繁体字（我們・這個）は字表の対象外。簡体字だけを見る。
- コードブロックは既定で走査しない。コード内の中国語コメントは `--keep-code` が要る。
- 1モデル・1日の実測。モデルの更新で分布は変わる。
- high の比較は 1800 トークンで行った。4096以上では件数が変わり得る（未測）。
- strict は修正回数を増やす。Hermes プラグインでは混入した行の修正が増えるので、長文では遅くなることがある。
