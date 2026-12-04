# 帰属表示（第三者データ）

このリポジトリには、第三者のデータから導出したファイルが1つあります。

## data/simplified_only.txt

- 出所: OpenCC（Open Chinese Convert）の `STCharacters.txt`
  <https://github.com/BYVoid/OpenCC>
- ライセンス: Apache License 2.0
- 加工: 簡体形が繁体形と異なる字（BMP のみ）を抽出し、常用漢字2136字と、日本語でも使う常用外字を除いた。
  加工は `rebuild_data.py` に全部書いてあります。
- Apache-2.0 の条件に従い、この帰属表示を残し、ライセンス本文への参照をここに置きます。
  Apache License 2.0 の本文: <https://www.apache.org/licenses/LICENSE-2.0>

## 常用漢字の一覧（ビルド時のみ）

- 出所: `nicknickovich/jouyou-kanji-list`（Wikipedia の常用漢字一覧を機械可読化したもの）
  <https://github.com/nicknickovich/jouyou-kanji-list>
- 使い方: `rebuild_data.py` が実行時に取得して字を落とすだけ。リポジトリには同リポジトリのファイルを同梱していません。

## コード

- このリポジトリのコードは MIT（`LICENSE`）。Contributor: tenhkspark

Apache License 2.0 の本文は `LICENSES/Apache-2.0.txt` に置いています。
