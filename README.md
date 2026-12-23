# KasugAI tu 対局ラボ

テトリスAI「KasugAI tu」（[KasugAI](https://github.com/fiss-vinbows/Tetris-KasugAI)をTet AI Lab向けに調整したもの）の重みを変えて、強くなるかを対局で確かめるリポジトリです。

- `RESULTS.md`：結果の一覧（自動で書かれます）
- `candidates/`：試す候補。1つ足すと、GitHub Actionsが対局を始めます
- `lab.json`：動かせる重みと範囲、局数、合格の線
- `MUSE.md`：候補を考えるAIへの指示
- `NOTES.md`：候補を考えるAIのメモ

## 対局の流れ

1. 候補の書き方を確かめます。範囲の外の値などは回しません。
2. 今の版と500局。52%以上なら次へ進みます。
3. 別のミノ順で1,000局。95%の誤差の範囲の下限が50%を超えたら合格です。

探索の量を決めて対局するので、機械の速さが違っても、同じ候補なら同じ結果になります。回すのは24時間に3件までです。

## ライセンス

対戦シミュレーターとAIの本体は、fiss-vinbowsさんのKasugAI（MIT、`engine/LICENSE-kasugai`）です。`engine/lab.patch`はTet AI Labでの変更で、同じMITライセンスです。このリポジトリは、KasugAIの作者とは関係ありません。
