# 検査の評価セット

`tests/evaluate.py` が，ここの答案を `hs_check.py` にかけて，誤検出と見逃しを規則・種類ごとに数える。
`tests/test_hs_check.py` の `TestEvalset` は，正しい答案に ERROR が1件でも出るか，`baseline.json` より悪くなると落ちる。

```sh
python3 -B tests/evaluate.py --details          # 表と，1件ずつの内訳
python3 -B tests/evaluate.py --script old.py    # 別の版を同じ答案で測る
python3 -B tests/evaluate.py --write-baseline   # 数を更新する（良くなったとき，答案を足したとき）
```

| ファイル | 中身 |
|---|---|
| `answers/` | モデルが書いた答案32本と問題文。採点者2人が，最終の答はどれも正しいとしたもの |
| `correct-a.md`〜`correct-d.md` | 教科書どおりに書いた答案と，まぎらわしい書き方・似た語 |
| `correct-lines.md` | 正しい式の一覧。右辺の数を1つ変えた式を作り，計算の見逃しも測る |
| `wrong-a.md`〜`wrong-e.md` | 誤りを1つ入れた答案。種類と，出てほしい規則を見出しに書く |

## 初めの1回の結果

規則を直すのに使った答案では，数が良く出る。そこで，組を書き足すたびに，規則を直す前の1回目の数を記録した。

| 組 | 本数 | 1回目 |
|---|---|---|
| `correct-b` | 44 | ERROR 0 本，WARN 1 本 |
| `correct-c` | 28 | ERROR 3 本，WARN 2 本（桁区切りの「,」，比 $a:b$，「問1=10点」の読み違い） |
| `correct-d` | 17 | ERROR 0 本，WARN 0 本 |
| `correct-lines` | 101 行 | ERROR 2 行（帯分数，$\sin\pi=0$ の計算誤差） |
| `wrong-b` | 82 | 見逃し 10 本 |
| `wrong-d` | 41 | 見逃し 9 本（うち2本は別の規則が見つけていた） |
| `wrong-e` | 42 | 見逃し 1 本 |

## 足すとき

- 規則を直す前に，まず答案を足して測る。見つかった例だけを通す規則にしない（言い方と TeX の書き方を変えた例も足す）。
- 見つかった例を個別に塞ぐ直しが続いたら，規則を減らすか WARN に下げる。
- 公開リポジトリなので，人名・ファイルの場所・教科書や過去問の本文を入れない。
