# high-school-skills

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-2.0.0-blue.svg)](.claude-plugin/plugin.json)
[![Claude Code plugin](https://img.shields.io/badge/Claude_Code-plugin-D97757.svg)](https://code.claude.com/docs/en/plugins)
[![Agent Skills](https://img.shields.io/badge/Agent_Skills-compatible-8A2BE2.svg)](https://agentskills.io/)

[English](#english)

日本の高校数学・物理の問題に「答案らしい」解答を書かせる Agent Skills と，教材用の図を SVG で描くスキルをまとめた Claude Code プラグインです。

## 何が変わるか

同じ問題 $`\displaystyle\lim_{x\to 0}\dfrac{e^{x}-1-x}{x^{2}}`$ を，スキルなしとスキルありで解かせた答案です。どちらも評価で DeepSeek v4.1 Flash が書いたものの抜粋で，「（前略）」「（中略）」の所を省き，見出しを太字に替えています。

**スキルなし**

> （前略）
>
> **解き方（マクローリン展開による）**
>
> $`e^x`$ のマクローリン展開より
>
> $$e^{x}=1+x+\frac{x^{2}}{2!}+\frac{x^{3}}{3!}+\cdots$$
>
> （中略）
>
> **別解（ロピタルの定理を2回）**
>
> $`x\to 0`$ で分子・分母ともに $`0`$ なのでロピタルの定理が使える。
>
> $$\lim_{x\to 0}\frac{e^{x}-1-x}{x^{2}}\overset{\text{L'H}}{=}\lim_{x\to 0}\frac{e^{x}-1}{2x}$$
>
> （中略）
>
> **答え：$`\dfrac{1}{2}`$**
>
> （$`e^x-1-x`$ が $`x^2`$ のオーダーで消える、という点がこの極限のポイントです。）

**スキルあり**

> **解答**
>
> $`t\neq 0`$ のとき
>
> 　$`e^{t}-1=\displaystyle\int_{0}^{t}e^{s}\,ds`$
>
> である。$`s`$ が $`0`$ と $`t`$ の間にあるとき，$`e^{s}`$ は $`1`$ と $`e^{t}`$ の間にあるから
>
> 　$`t<e^{t}-1<t e^{t}`$　……①
>
> [1] $`x>0`$ のとき
>
> $`0<t<x`$ とすると，$`t>0`$ であるから $`e^{t}<e^{x}`$ より $`t e^{t}<t e^{x}`$ であり，① より
>
> 　$`t<e^{t}-1<t e^{x}`$
>
> 両辺を $`t`$ について $`0`$ から $`x`$ まで積分すると
>
> 　$`\dfrac{x^{2}}{2}<e^{x}-1-x<\dfrac{x^{2}e^{x}}{2}`$
>
> （中略。$`x^{2}`$ で割り，[2] $`x<0`$ のときも同じように積分する）
>
> [1]，[2] より，$`x\neq 0`$ のとき $`\dfrac{e^{x}-1-x}{x^{2}}`$ は $`\dfrac{1}{2}`$ と $`\dfrac{e^{x}}{2}`$ の間にある。$`x\to 0`$ のとき $`e^{x}\to 1`$ であるから，はさみうちの原理により
>
> 　$`\displaystyle\lim_{x\to 0}\dfrac{e^{x}-1-x}{x^{2}}=\dfrac{1}{2}`$
>
> **答**　$`\dfrac{1}{2}`$
>
> ---
>
> 検査：ERROR 0 件・WARN 0 件

| | スキルなし | スキルあり |
|---|---|---|
| 解き方 | マクローリン展開とロピタルの定理（高校の範囲外） | 積分で不等式を作り，はさみうちの原理 |
| 解答のほかに | 別解と感想 | 何も書かない |
| 答 | 「答え：」（別の回では `\boxed`） | 独立した `**答**` の行 |
| 同梱の検査（1.1.0）にかけると | ERROR 12 件・WARN 3 件 | ERROR 0 件・WARN 0 件 |

## 入っているスキル

| スキル | できること |
|---|---|
| `high-school-math-answers` | 高校数学（数学Ⅰ・Ⅱ・Ⅲ・A・B・C，2022年度〜の新課程）の問題に，標準では「考え方＋減点されない答案＋ポイント」，指定時は答案のみを書く。答案の添削・点検にも使う。 |
| `high-school-physics-answers` | 高校物理（物理基礎・物理）の問題に，標準では「考え方（系の切り出し・見通し）＋減点されない答案＋ポイント（次元・極限チェック）」，指定時は答案のみを書く。答案の添削・点検にも使う。 |
| `svg-figures` | 高校数学・物理・化学の教材用の図（グラフ，図形，力の図，回路，光線図，構造式など）を SVG で描く。手描きの図の清書と，印刷図の再現を含む。 |

数学・物理のスキルは，標準では脱天下りの導入（`【考え方】`）・減点されない答案（`【解答】`＋`**答**`）・検算や見通し（`【ポイント】`／`【検算】`，任意）を出し，「答案のみ」「解答だけ」と指定されたときは `【解答】` と `**答**` だけを出します。範囲外の定理・記号（ロピタルの定理，外積，微分方程式など）は使わず，高校の方法に書き換えます。

svg-figures の見本（[`skills/svg-figures/examples/`](skills/svg-figures/examples/) に16枚）：

<p>
  <img src="skills/svg-figures/examples/parabola-area.png" alt="放物線と直線で囲まれた部分の図" height="150">
  <img src="skills/svg-figures/examples/incline-forces.png" alt="斜面上の物体にはたらく力の図" height="150">
  <img src="skills/svg-figures/examples/circuit.png" alt="回路図" height="150">
</p>

## インストール

### Claude Code

セッションの中で次を実行します（シェルからは先頭を `claude plugin` に替えます）。

```text
/plugin marketplace add Atsu-Taiyo/high-school-skills
/plugin install high-school-skills@high-school-skills
```

スキルは `high-school-skills:high-school-math-answers` のように，プラグイン名を前に付けた名前になります。

### Codex など，Agent Skills を読むツール

`skills/` の下の3つのフォルダが Agent Skills の形式です。そのツールのスキルの置き場にコピーします。Codex では，作業するリポジトリの `.agents/skills/` か，ホームの `~/.agents/skills/` です。

## 使い方

問題（画像でも文章でも）を渡して「解答を書いて」「この答案を添削して」「この図を SVG で描いて」と頼むと，合うスキルが使われます。

モデルがスキルを読まないことがあります（[評価](#評価)）。確実に使わせたいときは，プロジェクトの `CLAUDE.md` に次の1行を書きます。Codex では `AGENTS.md` に書き，フォルダをコピーして入れたときは名前から `high-school-skills:` を外します。

```text
高校数学・物理の問題を解くときと答案を添削するときは，必ず high-school-skills:high-school-math-answers か high-school-skills:high-school-physics-answers スキルを使う。
```

## 仕組み

数学・物理のスキルは，答案を書いたあとに同梱の機械検査 `scripts/hs_check.py` を回します（Python 3.9 以上の標準ライブラリだけ。モデルを呼ばず，外へ通信しません）。

```mermaid
flowchart LR
  W["答案を書く"] --> R1["hs_check.py run"]
  R1 --> F["候補を確かめて<br>1回だけ直す"]
  F --> R2["もう一度 run"]
  R2 --> V["提出の直前に verify"]
  R1 -- "候補なし" --> V
```

- 機械的に判定できる規則は `hs_check.py` が正本で，出力の各行が「なぜか → 何に直すか・何と照らすか」を示します。段階は3つです。
  - **ERROR**：機械で確実に言える誤り。示した数で計算が合わない，両辺の単位が違う，数式が描画できない，など。
  - **WARN**：文脈で決まるもの。範囲外の解法の疑い，論理の抜けの疑い，丸めた途中の値，有効数字の不ぞろいなど。
  - **書式**：記号の字形や区切りのそろえ方。誤りではありません。機械で直せるものは `--fix` で直します。
- 用語と範囲の規則の出典（学習指導要領・解説・教科書の資料）は [`term-sources.md`](skills/high-school-math-answers/references/term-sources.md) にあります。
- 解き方の禁止（ロピタルの定理を使わない，など）と，条件・十分性・場合分けのように検査では判定できないことは `SKILL.md` に書いてあります。

<details>
<summary>手で検査を回す</summary>

```sh
S=skills/high-school-math-answers          # 物理なら skills/high-school-physics-answers
python3 "$S/scripts/hs_check.py" lint --subject math --mode standard answer.md     # 標準モード（【考え方】→【解答】→任意の【ポイント】）を検査
python3 "$S/scripts/hs_check.py" lint --subject math --mode answer-only answer.md  # 答案のみモード（【解答】）を検査
python3 "$S/scripts/hs_check.py" lint --subject physics --mode standard --dimensions answer.md  # 物理の文字式の次元整合も検査
python3 "$S/scripts/hs_check.py" lint --subject math --fix answer.md               # 書式を直して書き戻してから検査
python3 "$S/scripts/hs_check.py" run --subject math --mode standard --final answer.md --problem problem.md
python3 "$S/scripts/hs_check.py" verify --final answer.md                          # 記録と同じ本文か
uv run --with sympy python3 "$S/scripts/hs_symcheck.py" diff 't*sin(t)' 'sin(t)+t*cos(t)' --var t  # 任意の SymPy 記号検算
```

- `run` は最終稿のハッシュと結果を `.hs-check/`（git の最上位か作業ディレクトリ）に記録します。場所は `--state-dir` か環境変数 `HS_CHECK_STATE_DIR` で変えられます。
- 答案が `![解図1](fig1.svg)` のように SVG を参照し，svg-figures が隣にあれば，`run` は `lint_svg.py` もかけます。
- `hs_check.py rules --subject math` が規則の一覧を出します。各スキルの `references/check-rules.md` はこの出力で，テスト（`python3 -B -m unittest discover -s tests`）が一致を確かめます。2つのスキルの `hs_check.py` は同じファイルです。
- 検査の誤検出と見逃しは，`tests/evalset/` の正しい答案と誤りを入れた答案で数えます（`python3 -B tests/evaluate.py`）。悪くなるとテストが落ちます。この組は規則を直すのに使った答案なので，そこでの見逃しの少なさは，初めて見る答案には当てはまりません。初めて見る答案で測った数は `tests/evalset/README.md` にあります。

</details>

## 評価

同じ5問（数学4・物理1，問題は画像）を各条件10回ずつ解かせ，Claude Opus が盲検で採点しました。1条件10回の小さな評価で，測ったのは 1.1.0 の開発中の版です。範囲外の方法（ロピタルの定理，テイラー展開，一様収束，微分方程式など）を答案で使った回の数は，次のとおりでした。

| モデル | スキルなし | スキルあり |
|---|---|---|
| gpt-6.2-sol | 8/10 | 0/10 |
| DeepSeek v4.1 Flash | 10/10 | 0/10 |
| Claude Haiku 5.5 | 9/10 | 3〜5/10（検査つきでスキルを読んだ回は 0〜1） |
| gpt-6-luna | 8/10 | 3〜6/10 |

小さいモデルはスキルを読まないことがあります。Haiku は10回のうち5〜9回しかスキルを読まず，読まなかった回はスキルなしと同じ解き方をしました。

## 注意

- 検査を回すと，時間とトークンが約2倍になります。速さを優先するなら，検査を省いてもスキルの本文だけで範囲外の方法は大きく減ります。
- Python が使えない環境では，`references/check-rules.md` で同じ規則を目で確かめます（検査を実行したことにはなりません）。
- 検査の結果は「検査を実行した」という記録で，答案の正しさの合格ではありません。

## svg-figures の補助スクリプト

`skills/svg-figures/scripts/` の Python スクリプト（作図の補助，体裁の検査，PNG への描画，原図との比較）は任意です。Python が無い環境でも，スキルの手順どおりに SVG を直接書いて目で点検できます。一部のスクリプトは Pillow・NumPy・OpenCV・Chrome を使います。

## ライセンス

MIT（[LICENSE](LICENSE)）。

---

## English

**high-school-skills** is a Claude Code plugin with three Agent Skills for Japanese high-school mathematics and physics. The skills are written in Japanese.

- `high-school-math-answers` and `high-school-physics-answers` write and review answers in the style of a Japanese exam answer, using only the notation, terms and methods of the current (2022–) curriculum. In the example at the top, the model without the skill uses a Maclaurin expansion and L'Hôpital's rule (both outside the curriculum); with the skill it integrates inequalities and applies the squeeze theorem.
- `svg-figures` draws textbook-style figures as SVG.

Install in Claude Code:

```text
/plugin marketplace add Atsu-Taiyo/high-school-skills
/plugin install high-school-skills@high-school-skills
```

For Codex and other tools that read Agent Skills, copy the folders under `skills/` into the tool's skills directory (for Codex, `.agents/skills/` in your repository or `~/.agents/skills/`).

Models do not always load the skills. To make sure they do, add a line such as "always use high-school-skills:high-school-math-answers or high-school-skills:high-school-physics-answers for math and physics problems" to `CLAUDE.md` or `AGENTS.md` (drop the `high-school-skills:` prefix if you copied the folders).

The math and physics skills ship `scripts/hs_check.py` (Python 3.9+, standard library only, no model calls, no network). It checks the rules that can be judged mechanically: notation, forbidden commands such as `\boxed`, format, and out-of-curriculum terms. The skill runs it after writing, fixes the findings once, and verifies the final text before submitting. A clean result means the checks ran, not that the answer is correct. Running the checker roughly doubles time and tokens.

In a small blind evaluation of a development build of 1.1.0 (5 problems, 10 runs per condition), answers using out-of-curriculum methods fell from 8–10 of 10 runs to 0 of 10 for gpt-6.2-sol and DeepSeek v4.1 Flash. Smaller models (Claude Haiku 5.5, gpt-6-luna) did not always load the skill and still used such methods in 3–6 of 10 runs.

License: [MIT](LICENSE).
