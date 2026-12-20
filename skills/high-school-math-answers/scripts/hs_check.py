#!/usr/bin/env python3
"""hs_check.py - 高校数学・物理の答案（Markdown＋LaTeX）の機械検査と，検査の記録。

標準ライブラリだけで動く（Python 3.9 以上）。モデルは呼ばない。外へ通信しない。__pycache__ を作らない。

  lint    答案を検査し，ERROR / WARN / 書式 を行番号つきで出す。
  run     lint をまとめて実行し（答案が参照する SVG 図があれば svg-figures の lint_svg.py も），
          最終稿のハッシュと結果を状態フォルダ（既定は git の最上位か作業ディレクトリの .hs-check/）に記録する。
  verify  最終稿が最後の run の記録と同じ本文かを照らす（読むだけ）。
  rules   規則の一覧を Markdown で出す（references/check-rules.md の元）。
  lint と run に --fix を付けると，書式のうち機械的に直せるものを答案のファイルに書き戻してから検査する。

3つの段階
  ERROR  機械で確実に言える誤りだけ。示した数で計算が合わない，数式が描画できない，両辺の単位が違う，など。
  WARN   文脈で決まるもの。範囲外の解法の疑い，論理の抜けの疑い。「どこを，何と照らすか」を示す。
  書式   読みやすさとそろえ方の好み。数学・物理の誤りではない。

処理の順
  1. Doc が本文を，数式・地の文・コード・問題文の引用に一度だけ分ける。
  2. norm_tex が TeX の書き方の違い（\\mathrm{d}，\\operatorname，\\dfrac，空白，\\left など）を1つの形に直す。
     norm_prose が地の文の全角・半角，強調の記号，段落の中の改行をならす。どちらも元の位置を覚えている。
  3. 規則は正規化した形だけを見る。元のつづりを問題にする書式の規則だけが，元の本文を見る。

返す状態は「検査を実行した」であって，答案の正しさの合格ではない。

このファイルは high-school-math-answers/scripts/ と high-school-physics-answers/scripts/ に同じものを置く
（どちらのスキルも単独で配置できるように）。正は math 側で，2つが同じであることをテストで確かめる。
"""
__version__ = "1.2.0"

import sys

sys.dont_write_bytecode = True

import argparse  # noqa: E402
import datetime  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
import unicodedata  # noqa: E402
from bisect import bisect_right  # noqa: E402

DISCLAIMER = ("この結果は検査を実行したことを示すだけで，答案の正しさ（解き方・計算・範囲）の合格を示すものではありません。")

SV = "svg-figures/SKILL.md"

BOTH = ("math", "physics")
MATH = ("math",)
PHYS = ("physics",)
STYLE = "書式"
LEVELS = ("ERROR", "WARN", STYLE)

# ---------------------------------------------------------------------------------------------
# 規則の表。id: (段階, 科目, なぜか, 何に直すか・何と照らすか)
# ---------------------------------------------------------------------------------------------
RULES = {
    # --- ERROR：計算
    "calc": ("ERROR", BOTH, "示した数で計算すると，等号・不等号の両側が合わない",
        "両側を計算し直し，誤っている側を直す"),
    "unit-equation": ("ERROR", BOTH, "等号の両側の単位が，同じ量の単位でない",
        "単位を両側で照らし，誤っている側を直す"),
    # --- ERROR：描画できない
    "dollar-unclosed": ("ERROR", BOTH, "$ が閉じていないと以降の本文が数式として崩れる",
        "$ を対にする（閉じ忘れ，または段落をまたいでいる）"),
    "display-blank": ("ERROR", BOTH, "$$ の中の空行で数式が切れて描画されない",
        "$$ の中に空行を入れない"),
    "env-pair": ("ERROR", BOTH, "\\begin と \\end が対応せず，式が描けない",
        "同じ数式の中で \\begin{…} と \\end{…} を対にする"),
    "brace-pair": ("ERROR", BOTH, "{ と } の数が合わず，式が描けない",
        "波括弧の対応を直す"),
    "unknown-macro": ("ERROR", BOTH, "KaTeX・MathJax の標準に無い命令で，描画されない",
        "標準の命令で書く（{}_{n}\\mathrm{C}_{r}，\\vec{a}，単位は \\mathrm{m/s}，表は \\begin{array}）"),
    "double-script": ("ERROR", BOTH, "同じ文字に上付き（下付き）が2つ続き，描画でエラーになる",
        "波括弧でまとめる（{x^{2}}^{3}，または (x^{2})^{3}）"),
    "table-pipe": ("ERROR", BOTH, "表の中の | は列の区切りと衝突して表が崩れる",
        "表の中の数式に縦線 | を書かない（\\lvert x\\rvert）"),
    # --- WARN：計算・単位・有効数字
    "calc-rounded": ("WARN", BOTH, "丸めた途中の値で計算すると，示した結果と末位が合わない",
        "示した数で計算し直すか，丸める前の値で計算したことが読み手に分かるように書く"),
    "calc-scale": ("WARN", BOTH, "両側が10の累乗倍だけ違う",
        "単位の換算（cm と m，g と kg など）を省いたのか，桁の誤りかを確かめ，換算を式に書く"),
    "algebra": ("WARN", BOTH, "文字に数を入れると，等号の両側の値が合わない",
        "式変形を1行ずつ確かめる（条件を使った置き換えなら，その条件を書く）"),
    "derivative": ("WARN", MATH, "直前に定めた関数を微分した式と，示した導関数が合わない",
        "微分し直す（別の関数の導関数なら，どの関数かを書く）"),
    "root": ("WARN", BOTH, "示した解を直前の方程式に代入しても成り立たない",
        "解を元の方程式に代入して確かめる"),
    "unit-missing": ("WARN", PHYS, "数値の答に単位が見当たらない",
        "問われた量の単位を付ける（比・効率・係数のように単位のない量なら，そのままでよい）"),
    "unit-quantity": ("WARN", PHYS, "量の名前と単位が合わない",
        "何の量を答えたかと，その量の単位を照らす"),
    "sigfig": ("WARN", PHYS, "答の有効数字の桁数が，問題の指定またはほかの答とそろっていない",
        "問題の指定（なければ与えられた数値）の桁数と照らし，最後に1回だけ丸める"),
    # --- WARN：範囲外の解法の疑い（語は SCOPE_WORDS）
    "scope-word": ("WARN", BOTH, "高校の教科書の本文にない解法の疑い", ""),
    "scope-lhopital": ("WARN", MATH, "分母と分子を別々に微分して極限を求めている（ロピタルの定理）疑い",
        "名前を書かなくても範囲外の解法になる。式変形・はさみうちの原理・微分係数の定義に書き換える"),
    "scope-taylor": ("WARN", BOTH, "関数を2次以上の整式に展開している（テイラー展開・高次の近似）疑い",
        "数学は差をとった関数の増減，物理は問題が与えた近似式（1次）に書き換える"),
    "scope-cross": ("WARN", BOTH, "ベクトルの外積を使っている疑い",
        "数学は内積が 0 の連立方程式，物理は大きさとフレミングの左手の法則で書く"),
    "scope-plane": ("WARN", MATH, "点と平面の距離の公式を使っている疑い（教科書では発展）",
        "垂線の足を，平面上にある条件と垂直条件から求める"),
    "scope-partial": ("WARN", BOTH, "偏微分・未定乗数を使っている疑い",
        "1文字を固定して1変数の関数とみるか，条件式で1文字を消す"),
    "scope-arc": ("WARN", BOTH, "逆三角関数は高校の範囲外",
        "角を文字でおく（「$\\tan\\alpha=2$ を満たす角 $\\alpha$」）。積分は $x=\\tan\\theta$ などの置換積分"),
    "scope-hyperbolic": ("WARN", BOTH, "双曲線関数は高校の範囲外",
        "$\\dfrac{e^{x}-e^{-x}}{2}$ をそのまま書く"),
    "scope-complex-exp": ("WARN", BOTH, "複素数の指数関数（オイラーの公式）は高校の範囲外",
        "数学は極形式（$\\cos\\theta+i\\sin\\theta$），物理は最大値と位相のずれで書く"),
    "scope-landau": ("WARN", MATH, "ランダウの記号 o( )・O( ) は高校の範囲外",
        "差をとった関数の増減・式変形・はさみうちの原理で示す"),
    "scope-det": ("WARN", BOTH, "行列式は高校の範囲外",
        "連立方程式，または面積・体積の公式で書く"),
    "scope-calculus": ("WARN", PHYS, "物理の答案で微分・積分の記号を使っている（教科書では巻末などの発展）",
        "変化の割合はグラフの傾き $\\dfrac{\\Delta x}{\\Delta t}$，仕事や変位はグラフの面積，単振動は $a=-\\omega^{2}x$ の形で書く。問題文が与えた式ならそのままでよい"),
    "scope-transient": ("WARN", PHYS, "過渡現象を指数関数で表している疑い",
        "「スイッチを入れた直後」と「十分時間が経過した後」の2つの状態で論じる"),
    "scope-rotation": ("WARN", PHYS, "剛体の回転（慣性モーメント）の式を使っている疑い",
        "剛体はつり合いだけを扱う。問題文が与える関係式で解く"),
    "scope-course": ("WARN", MATH, "問題の科目より先の道具を使っている疑い",
        "問題の科目までの道具で解き直す"),
    "congruence": ("WARN", MATH, "合同式は発展の事項",
        "定義を書いてから使っているかを確かめる（割った余りで分類する書き方なら要らない）"),
    # --- WARN：論理の抜けの疑い
    "log-domain": ("WARN", MATH, "対数の方程式・不等式で，真数の条件が見当たらない",
        "真数が正である条件を先に書き，求めた値がそれを満たすかを照らす"),
    "am-gm-equality": ("WARN", MATH, "相加平均と相乗平均の関係を使っているが，等号が成り立つ場合が見当たらない",
        "等号が成り立つ条件と，そのときの文字の値を書く"),
    "square-check": ("WARN", MATH, "両辺を2乗した後の確かめが見当たらない",
        "求めた値が元の式を満たすかを代入して書く（両辺が0以上と示してあるなら要らない）"),
    "divide-zero": ("WARN", MATH, "文字で両辺を割っているが，その文字が0でないことが見当たらない",
        "0でない根拠を書くか，0のときを分ける。不等式なら符号でも分ける"),
    "gauss-misuse": ("WARN", MATH, "ガウス記号の性質の取り違えの疑い",
        "定義 $[x]\\leqq x<[x]+1$ に戻って照らす（和や定数倍は，記号の外に分けられない）"),
    "iff": ("WARN", MATH, "⇔ は，両方の向きが成り立つときだけ使える",
        "2乗・分母を払う・文字の消去の所で，逆も成り立つかを確かめる。片方だけなら「よって」でつなぐ"),
    "obvious": ("WARN", BOTH, "「明らか」「自明」だけでは理由にならない",
        "根拠になる条件や定理を書く"),
    "sufficient": ("WARN", MATH, "条件を求める問題で「〜であればよい」と書くと，十分条件しか示していないことになる",
        "必要性も示しているかを照らす（同値なら「〜となるための条件は」）"),
    # --- WARN：答案に残ったメモ
    "memo": ("WARN", BOTH, "検算や作業のメモが答案に残っている疑い",
        "自分のための検算なら消す（同値でない変形の後の確かめは，答案の論理として残す）"),
    "memo-file": ("WARN", BOTH, "作業の報告が答案に残っている疑い",
        "図の保存・ファイル名・描画の確認などは答案の外に書く"),
    "memo-scope": ("WARN", BOTH, "範囲外と断って使っている疑い",
        "断り書きではなく，範囲内の方法で書く"),
    "code-wrap": ("WARN", BOTH, "コードブロックの中では数式が描画されない",
        "全体をコードブロックで囲まない（ソースを渡す約束なら，そのままでよい）"),
    "eqno-problem": ("WARN", BOTH, "問題文の番号と式番号が衝突する",
        "問題文の丸数字が選択肢・空欄・条件の番号なら，式番号は (a)(b)… にする"),
    "fig-number": ("WARN", BOTH, "問題の図と解答の図の番号が衝突する",
        "問題に図があるときは解答の図を「解図1」，問題の図を「問題の図1」と書く"),
    "svg-missing": ("WARN", BOTH, "参照した図が無い", "答案が参照する SVG 図が見つからない"),
    "answer-missing-proof": ("WARN", MATH, "（証明終）の後に本文が続いている",
        "証明の後で求めたものがあれば「**答**」の行に書く"),
    # --- 書式：自動で直せるもの（--fix）
    "ineq": (STYLE, BOTH, "教科書の不等号は ≦ ≧", "不等号は \\leqq・\\geqq"),
    "ln": (STYLE, BOTH, "教科書の自然対数は log", "自然対数は \\log"),
    "phi": (STYLE, BOTH, "教科書の φ は \\varphi の字形", "φ は \\varphi"),
    "implies": (STYLE, BOTH, "教科書の「ならば」は ⇒", "「ならば」は \\Rightarrow"),
    "approx": (STYLE, BOTH, "教科書の「ほぼ等しい」は ≒", "ほぼ等しいは \\fallingdotseq，分布は「…に従う」"),
    "binom": (STYLE, BOTH, "教科書の組合せの記号は C", "組合せは {}_{n}\\mathrm{C}_{r}"),
    "boxed": (STYLE, BOTH, "答は枠で囲まず，答の行で示す", "\\boxed を外し，独立した行の「**答**　…」に書く"),
    "frac": (STYLE, BOTH, "文中の \\frac は小さく組まれる", "文中の分数は \\dfrac（別行の式と，指数・添字の中は \\frac でよい）"),
    "displaystyle": (STYLE, BOTH, "文中の lim・Σ・∫ は小さく組まれて読みにくい", "文中の \\lim・\\sum・\\int には \\displaystyle"),
    "paren-delim": (STYLE, BOTH, "\\( \\) と \\[ \\] は環境によって描画されない", "数式の区切りは $…$・$$…$$"),
    "touten": (STYLE, BOTH, "教科書の句読点は「，」「。」", "句読点は「，」「。」（指定があれば従う）"),
    "text-unit": (STYLE, BOTH, "\\text{} の単位は字体が本文と違う", "単位は \\mathrm{}"),
    "unit-nospace": (STYLE, PHYS, "数値と単位がくっつく", "数値と単位の間は空白1つ（3.0\\ \\mathrm{m/s}）"),
    "vec-subscript": (STYLE, BOTH, "矢印が添字まで伸びて教科書の形と違う", "添字は矢印の外（\\vec{e}_1）"),
    "term-condenser": (STYLE, PHYS, "指導要領・解説の表記は「コンデンサー」", "コンデンサー（問題文の表記があれば合わせる）"),
    # --- 書式：自分で直すもの
    "symbol": (STYLE, BOTH, "高校の教科書で見かけない記号", "言葉か教科書の記号で書く"),
    "bold-vector": (STYLE, BOTH, "教科書のベクトルは矢印で書く", "ベクトルは \\vec{a}"),
    "cond-prob": (STYLE, MATH, "教科書の条件付き確率の記号と違う", "条件付き確率は $P_{A}(B)$"),
    "max-min": (STYLE, MATH, "max・min は教科書の本文の記号でない", "「最大値」「最小値」と言葉で書くか，意味を添える"),
    "column-vector": (STYLE, BOTH, "教科書のベクトルの成分は横に並べる", "$(a_{1},a_{2})$ と書く（行列を扱う問題なら，そのままでよい）"),
    "therefore": (STYLE, BOTH, "∴ ∵ は答案の文でなく記号でつなぐことになる", "「よって」「…であるから」"),
    "words-en": (STYLE, MATH, "英語の略語は答案の言葉でない", "「…を満たす」「…と同値」「（証明終）」"),
    "env": (STYLE, BOTH, "環境によって描画できない", "複数行は $$\\begin{aligned}…\\end{aligned}$$"),
    "tag-label": (STYLE, BOTH, "環境によって描画できない", "式番号は「　$式$　……①」の形で数式の外に書く"),
    "macro-def": (STYLE, BOTH, "定義した命令は，貼り付けた先で描画されないことがある", "命令を定義せず毎回そのまま書く"),
    "circled-in-math": (STYLE, BOTH, "丸数字は KaTeX のフォントに無く，位置がずれることがある",
        "丸数字・丸囲み文字は数式の外に書く。式番号は「　$x+y=3$　……①」の形（行頭と「……①」の前は全角空白）"),
    "text-long": (STYLE, BOTH, "数式の中の長い文は字体と改行が本文とずれる", "説明文は地の文に出す"),
    "text-blank": (STYLE, PHYS, "空欄の記号は量でない",
        "空欄の記号を数式に入れない（$\\text{ア}=mg\\sin\\theta$ → 「**答**　ア：$mg\\sin\\theta$」）"),
    "unit-italic": (STYLE, PHYS, "単位が斜体になり量記号と区別できない", "単位は立体で数値との間に空白1つ（3.0\\ \\mathrm{m/s}）"),
    "aligned-anchor": (STYLE, MATH, "整列点が関係記号の直前にないため，ほかの行と記号の列がずれる",
        "関係記号の手前に整列点を置く（=B や =&B は &=B）。式や不等号の向きは変えない"),
    "aligned-guide": (STYLE, MATH, "複数の関係式に整列点が1つもないため，右端でそろう",
        "関係記号でそろえるなら a&=b と &=c の2行，左端でそろえるなら &x=1 と &y=2 の2行。独立した式の左辺は残す"),
    "bullet": (STYLE, BOTH, "箇条書きは推論のつながりが見えにくい", "文でつなぐか (i)(ii)・[1][2] で区切る"),
    "answer-missing": (STYLE, BOTH, "答がどこか見つけにくい", "独立した行の「**答**　…」で閉じる"),
    "answer-inline": (STYLE, BOTH, "答が本文に埋もれて見つけにくい", "**答** を独立した行にする"),
    "after-answer": (STYLE, BOTH, "答案は **答** で閉じる決まり", "最後の **答** の後の本文を消す（利用者への連絡なら --- で区切る）"),
    "check-line": (STYLE, BOTH, "返答の末尾の検査の行は件数だけを書く決まり",
        "--- の後は「検査：ERROR n 件・WARN n 件」の1行だけにする"),
    "kaitou-missing": (STYLE, BOTH, "答案は「**解答**」で始める決まり", "「**解答**」の行を置く（既存の書式に合わせたのなら要らない）"),
    "sections": (STYLE, BOTH, "求められない限り解答と答だけを書く決まり", "頼まれていない方針・解説・別解・参考は書かない"),
    "eqno-format": (STYLE, BOTH, "式番号の書式をそろえている", "式番号の書式は「　$式$　……①」（行頭に全角空白，文中数式，全角空白，「……」，番号）"),
    "eqno-paren-digit": (STYLE, BOTH, "(1)(2) は小問の番号と紛れる", "式番号に (1)(2) を使わない"),
    "eqno-mixed": (STYLE, BOTH, "1題の中で番号の系列が変わると参照が紛らわしい", "式番号の系列を1つにそろえる"),
    "eqno-display-mix": (STYLE, BOTH, "番号つきの式だけ字下げで前後が中央寄せだと見た目がそろわない",
        "番号つきの式がある導出では，1行の式も「　$式$」の字下げにそろえる（$$ は複数行の aligned・cases だけ）"),
    "desu-masu": (STYLE, BOTH, "答案は「である」体", "文体は「である」体（指定があれば従う）"),
    "alt-text": (STYLE, BOTH, "代替テキストの記号は描画で崩れることがある", "画像の代替テキストは図の名前だけの平文にする"),
}

# 元のつづりを見る書式の規則。(id, 科目, 正規表現, 出力に出す直し方。None なら RULES のもの)
_END = r"(?![A-Za-z])"
SPELLING = [
    ("boxed", BOTH, r"\\f?boxed" + _END, None),
    ("ineq", BOTH, r"\\(?:le|ge|leq|geq|leqslant|geqslant)" + _END + r"|[≤≥]", None),
    ("implies", BOTH, r"\\(?:implies|Longrightarrow)" + _END + r"|⟹", None),
    ("ln", BOTH, r"\\ln" + _END, None),
    ("phi", BOTH, r"\\phi" + _END + r"|ϕ", None),
    ("approx", BOTH, r"\\(?:approx|simeq|sim)" + _END + r"|≈", None),
    ("binom", BOTH, r"\\[dt]?binom" + _END, None),
    ("symbol", BOTH, r"\\(?:forall|exists|nexists)" + _END + r"|[∀∃]", "「すべての…について」「…が存在する」と言葉で書く"),
    ("symbol", BOTH, r"\\prod" + _END, "積は書き並べる（$a_{1}a_{2}\\cdots a_{n}$，$n!$）"),
    ("symbol", BOTH, r"\\mathbb" + _END, "「$x$ は実数」「$n$ は自然数」と言葉で書く"),
    ("symbol", BOTH, r"\\(?:land|lor|lnot|neg|wedge|vee)" + _END, "「かつ」「または」「…でない」"),
    ("symbol", MATH, r"\\(?:langle|rangle)" + _END, "内積は $\\vec{a}\\cdot\\vec{b}$"),
    ("symbol", MATH, r"\\[lr]?Vert" + _END, "ベクトルの大きさは \\lvert \\rvert"),
    ("symbol", BOTH, r"\\(?:cot|sec|csc)" + _END, "$\\dfrac{1}{\\tan\\theta}$ などで書く"),
    ("symbol", BOTH, r"\\exp" + _END, "$e^{x}$ と書く"),
    ("symbol", MATH, r"\\(?:lfloor|rfloor|lceil|rceil)" + _END, "[x]（定義を添える）"),
    ("symbol", MATH, r"\\nmid" + _END, "「…の倍数でない」と言葉で書く"),
    ("symbol", MATH, r"\\(?:gcd|lcm)" + _END + r"|\\(?:mathrm|operatorname)\{lcm\}", "「最大公約数」「最小公倍数」"),
    ("symbol", MATH, r"\\bmod" + _END, "「$a$ を $b$ で割った余り」"),
    ("symbol", MATH, r"\\Pi\s*_", "重複順列は $n^{r}$"),
    ("symbol", MATH, r"\\mapsto" + _END, "「関数 $y=f(x)$」と書く"),
    ("symbol", MATH, r"\\(?:square|blacksquare|Box|qed)" + _END + r"|[□■∎]", "「（証明終）」"),
    ("symbol", MATH, r"\\triangleq" + _END + r"|(?<![<>!=]):=", "「…とおく」「…と定める」"),
    ("bold-vector", BOTH, r"\\(?:mathbf|boldsymbol|bm)(?:\s*\{\s*(?:[A-Za-z]|\\(?:alpha|beta|gamma))\s*\}|\s+[A-Za-z](?![A-Za-z]))", None),
    ("cond-prob", MATH, r"P\s*\(\s*[^()$]*?\\mid" + _END + r"|P\s*\(\s*[A-Z]\s*\|\s*[A-Z]\s*\)", None),
    ("max-min", MATH, r"\\(?:max|min)" + _END, None),
    ("column-vector", BOTH, r"\\begin\{[pb]matrix\}(?:(?!\\end|&|\\\\).)*\\\\(?:(?!&).)*?\\end\{[pb]matrix\}", None),
    ("therefore", BOTH, r"\\(?:therefore|because)" + _END + r"|[∴∵]", None),
    ("words-en", MATH, r"(?<![\\A-Za-z])(?:s\.t\.|iff|Q\.E\.D\.?|QED|w\.l\.o\.g\.?)(?![A-Za-z])", None),
    ("env", BOTH, r"\\begin\{(?:align|equation|eqnarray|gather|multline|flalign)\*?\}", None),
    ("tag-label", BOTH, r"\\(?:tag|label|ref|eqref)" + _END, None),
    ("macro-def", BOTH, r"\\(?:newcommand|renewcommand|def|DeclareMathOperator)" + _END, None),
    ("circled-in-math", BOTH, r"\\textcircled" + _END, None),
    ("text-long", BOTH, r"\\(?:mbox|hbox)" + _END, None),
    ("vec-subscript", BOTH, r"\\vec\s*\{\s*\\?[A-Za-z]+\s*_", None),
    ("unknown-macro", BOTH, r"\\(?:nCr|nPr|[Pp]ermutation|[Cc]ombination|vector|Vec|si|SI|qty|unit|num|ang|celsius|ohm|arc|wideparen|parallelogram|sfrac"
     r"|abs|norm|p?dv|vb|va|ding|maru|ooalign|C|Q|sech|csch|arcsinh|arccosh|arctanh|arccot)" + _END + r"|\\begin\{tabular\}", None),
]

# 範囲外の解法の疑い。地の文の語だけを見る。どれも WARN で，問題文にある語は出さない。
# 「誤り」と示せる一次資料は無い。出典は references/term-sources.md
# (語, 科目, 何と照らすか)
SCOPE_WORDS = [
    (r"ロピタル|[Ll].?H[oôó]s?pital", BOTH, "式変形（約分・有理化・$\\dfrac{\\sin x}{x}$ の形を作る），はさみうちの原理，微分係数の定義"),
    (r"(?:Taylor|Maclaurin|テーラー)(?:展開|の定理|級数)|テイラー(?:展開|の定理|級数)|マクローリン|(?:べき|冪|ベキ)級数|級数展開", BOTH, "差をとった関数の増減。物理は問題が与えた1次の近似式"),
    (r"イプシロン.?デルタ|[εδ]-?[δN]論法", MATH, "「限りなく近づく」とはさみうちの原理"),
    (r"単調(?:増加|減少)?(?:で|かつ)(?:上に|下に)?有界", MATH, "極限値の候補との差を等比数列で抑え，はさみうちの原理で示す"),
    (r"外積(?![極み立分])|ベクトル積", BOTH, "数学は内積が 0 の連立方程式，物理は大きさとフレミングの左手の法則"),
    (r"行列式|逆行列|固有値|固有ベクトル", BOTH, "連立方程式，漸化式の変形，加法定理"),
    (r"点と平面の距離", MATH, "垂線の足を，平面上にある条件と垂直条件から求める（教科書では発展）"),
    (r"平面の方程式", MATH, "平面上の点の条件をベクトルで表す（教科書では発展）"),
    (r"フェルマーの小定理|オイラーの定理", MATH, "余りの周期を具体的に計算するか，二項定理で展開する"),
    (r"中国(?:式)?(?:の)?剰余定理", MATH, "一方の条件を他方に代入し，1次不定方程式として解く"),
    (r"イェンセン|ジェンセン", MATH, "相加平均と相乗平均の大小関係，差をとった関数の増減"),
    (r"コーシー.?シュワル[ツッ]|シュワル[ツッ]の不等式|Schwarz", MATH, "（左辺）−（右辺）を平方の和に変形する。内積の大きさの関係から導いてもよい"),
    (r"並べ替え(?:の)?不等式|チェビシェフ", MATH, "差をとって因数分解する"),
    (r"未定乗数", MATH, "条件式で1文字を消す，$x+y=k$ とおいて共有点をもつ条件にする"),
    (r"偏微分|偏導関数|重積分", BOTH, "1つの文字を固定して，もう1つの文字の関数とみる"),
    (r"パップス.?ギュルダン|ギュルダン", MATH, "回転体の体積は断面積の積分で計算する"),
    (r"バウムクーヘン|バームクーヘン|円筒分割|傘型分割|傘型積分", MATH, "断面積の積分で計算する。使うなら導出を書く"),
    (r"逆三角関数|アーク(?:サイン|コサイン|タンジェント)", MATH, "$x=\\tan\\theta$ などの置換積分。角は「$\\tan\\alpha=2$ を満たす角 $\\alpha$」と定める"),
    (r"双曲線関数|ハイパボリック", MATH, "$\\dfrac{e^{x}+e^{-x}}{2}$ をそのまま書く"),
    (r"オイラーの公式", MATH, "極形式とド・モアブルの定理（教科書では発展）"),
    (r"微分方程式", BOTH, "教科書では発展。問題が誘導しているかを確かめる。物理は $a=-\\omega^{2}x$ の形や問題の関係式で書く"),
    (r"広義積分|ガンマ関数|ベータ関数", MATH, "定積分の極限，部分積分の漸化式で書く"),
    (r"トレミー|スチュワートの定理", MATH, "余弦定理と，円に内接する四角形の性質"),
    (r"包絡線", MATH, "文字についての方程式が実数解をもつ条件，または1文字を固定した値域"),
    (r"ベイズの定理", MATH, "条件付き確率の定義と乗法定理"),
    (r"不偏分散|t分布", MATH, "標本の大きさで割る分散と，正規分布による推定・検定"),
    (r"母関数|生成関数", MATH, "漸化式，二項定理"),
    (r"一様(?:に)?収束|項別(?:積分|微分)|(?:極限|積分|無限和)と(?:極限|積分|無限和)(?:の順序)?[をの]?(?:交換|入れ替え)", MATH,
     "極限をとる前に不等式ではさみ，はさみうちの原理で極限を求める"),
    (r"コーシーの?平均値", MATH, "差をとった関数の増減，1つの関数への平均値の定理（教科書では発展）"),
    (r"ノルム|単射|全射|全単射|逆写像|同値類|剰余類|閉包|開集合|収束半径|絶対収束|狭義単調|上界|下界|連続微分可能|線形独立|線形結合", MATH,
     "誤りではないが，指導要領・解説に見当たらない語。定義を書くか，内容を言葉で書く"),
    (r"ナブラ|線積分|面積分|変分原理|ラグランジアン|ハミルトニアン|仮想仕事", PHYS, "運動方程式とつり合いの式"),
    (r"慣性モーメント|回転の運動方程式|回転(?:の)?運動エネルギー", PHYS, "剛体はつり合いだけ。問題文が与える関係式で解く"),
    (r"角運動量", PHYS, "面積速度一定の法則（ケプラーの第2法則）"),
    (r"換算質量|重心系", PHYS, "運動量保存の法則と力学的エネルギー保存の法則の連立"),
    (r"コリオリ", PHYS, "静止した観測者から見て解く"),
    (r"有効ポテンシャル", PHYS, "力学的エネルギー保存の法則と万有引力による位置エネルギー"),
    (r"エントロピー", PHYS, "各過程の熱量から計算する"),
    (r"マクスウェル分布|等分配(?:の法)?則", PHYS, "単原子分子理想気体の内部エネルギーの式"),
    (r"波動方程式|フーリエ|群速度|分散関係", PHYS, "正弦波の式と，波の速さ・振動数・波長の関係"),
    (r"フレネルの(?:式|公式)|レンズメーカー", PHYS, "反射での位相の変化，レンズの式"),
    (r"ビオ.?サバール", PHYS, "直線電流・円形電流・ソレノイドの公式（教科書では発展）"),
    (r"アンペールの法則|ガウスの法則", PHYS, "積分の形で使っていないかを確かめる。教科書の公式か，電気力線の本数で書く"),
    (r"複素インピーダンス|フェーザ", PHYS, "電圧と電流の最大値の関係と位相のずれ"),
    (r"時定数", PHYS, "「直後」と「十分時間が経過した後」の2つの状態で論じる"),
    (r"マクスウェル方程式|変位電流|ポインティング", PHYS, "教科書の電磁誘導の法則"),
    (r"電気影像|鏡像法", PHYS, "静電誘導と電気力線の性質"),
    (r"シュレー?ディンガー|波動関数", PHYS, "ボーアの量子条件と振動数条件"),
    (r"崩壊定数", PHYS, "半減期の式"),
]

# 作業メモ（地の文）
MEMO = [
    (r"検算(?:する|して|した|より|：|:|す)|[（(]確認[:：]|(?:^|。)確認[:：]", "memo"),
    (r"保存しました|書き出しました|出力しました|生成しました|描画を確認|描画しました|\.svgに", "memo-file"),
    (r"範囲外(?:だが|ですが|であるが|の方法だが)|発展(?:的|事項|内容|扱い)?(?:だが|ですが|であるが)", "memo-scope"),
]

ANSWER_RE = re.compile(r"^\s*\*\*\s*答\s*(?:[（(][^）)*]*[）)])?\s*\*\*")
PROOF_END_RE = re.compile(r"[（(]\s*証明終(?:わり)?\s*[)）]")
CHECK_LINE_RE = re.compile(
    r"^(?:\*\*)?検査(?:\*\*)?\s*[：:]\s*ERROR\s*\d+\s*件\s*[・，,、]\s*WARN\s*\d+\s*件(?:\s*[・，,、]\s*書式\s*\d+\s*件)?[。]?$")
SECTION_WORDS = r"(?:方針|解説|別解|参考|補足|考え方|解き方の方針|ポイント)"
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳㉑㉒㉓㉔㉕㉖㉗㉘㉙㉚㋐㋑㋒㋓㋔㋕㋖㋗㋘㋙㋚㋛㋜㋝㋞"
EQNO = r"(?:[" + CIRCLED + r"]|\([a-z]\)|\((?:i|ii|iii|iv|v|vi|vii|viii|ix|x)\)|\([A-Z]\)|\(\d+\))"


def message(why, fix):
    """検査の出力の1行：なぜか → 何に直すか。"""
    return "{} → {}".format(why, fix) if why and fix else why or fix


# ---------------------------------------------------------------------------------------------
# 本文を分ける
# ---------------------------------------------------------------------------------------------
class Doc:
    """答案を，数式・地の文・コード・問題文の引用に分けて持つ。"""

    def __init__(self, text, problem=None):
        self.findings = []
        self.code_wrapped = False
        self.problem = problem or ""
        stripped = text.strip()
        if re.match(r"^(```|~~~)[^\n]*\n", stripped) and re.search(r"\n(```|~~~)\s*$", stripped):
            fence = stripped[:3]
            inner = stripped.split("\n", 1)[1]
            inner = inner[: inner.rstrip().rfind(fence)]
            if fence not in inner:
                self.code_wrapped = True
                lead = text[: text.find(stripped)].count("\n") + 1
                text = "\n" * lead + inner
        self.text = text
        self.clean = _mask_quotes(_mask_code(text), self.problem)
        self.lines = self.clean.split("\n")
        self.starts = [0] + [i + 1 for i, ch in enumerate(self.clean) if ch == "\n"]
        self.segments, self.delim_problems = _math_segments(self.clean)
        self.math_mask = _mask_ranges(self.clean, [(s, e) for s, e, _k, _b in self.segments])
        self.prose_lines = self.math_mask.split("\n")
        self.display_lines = set()
        for s, e, kind, _b in self.segments:
            if kind != "inline":
                self.display_lines.update(range(self.line_of(s), self.line_of(e) + 1))
        # 正規化した形。規則はここだけを見る
        self.math = [Math(body, s + (1 if kind in ("inline", "bare") else 2), s, e, kind)
                     for s, e, kind, body in self.segments]
        self.prose, self.prose_pos = norm_prose(self.clean, self.segments)
        self.all_math = "\n".join(m.s for m in self.math)
        self.bare = bare_math(self.math_mask)

    def line_of(self, offset):
        return bisect_right(self.starts, offset)

    def add(self, rid, line, excerpt="", fix=None, why=None, level=None):
        base, _subj, rwhy, rfix = RULES[rid]
        self.findings.append({"level": level or base, "id": rid, "line": line,
                              "message": message(why or rwhy, fix or rfix), "ref": None, "excerpt": _one_line(excerpt)})

    def line_text(self, ln):
        return self.lines[ln - 1] if 0 < ln <= len(self.lines) else ""

    def prose_at(self, start, end, before=40, after=40):
        """本文の [start, end) の前後の地の文（正規化した形。数式は ◇）。"""
        a = bisect_right(self.prose_pos, start - 1)
        b = bisect_right(self.prose_pos, end - 1)
        return self.prose[max(0, a - before):a], self.prose[b:b + after]


def _one_line(text, limit=60):
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[:limit] + "…"


def _mask_code(text):
    """コードブロックと `コード` を空白にする（改行は残す）。"""
    masked = _mask_ranges(text, [m.span() for m in re.finditer(r"(?ms)^[ \t]*(```|~~~)[^\n]*\n.*?^[ \t]*\1[ \t]*$", text)])
    masked = _mask_ranges(masked, [m.span() for m in re.finditer(r"(?s)<svg\b.*?</svg>", masked)])
    return _mask_ranges(masked, [m.span() for m in re.finditer(r"(`+)(?!`)(.+?)(?<!`)\1(?!`)", masked)])


def _mask_quotes(text, problem):
    """問題文の引用を空白にする。引用の記号（>）の行，「問題」の見出しから「解答」の見出しまで，問題文と同じ行。"""
    head = r"^[ \t]*(?:#{1,6}[ \t]*|\*\*|【)[ \t]*"
    ranges = [m.span() for m in re.finditer(r"(?m)^[ \t]*>[^\n]*$", text)]
    m = re.search(r"(?m)" + head + r"問題(?:文)?[ \t]*(?:\*\*|】)?[ \t]*$", text)
    if m:
        end = re.compile(r"(?m)" + head + r"解答").search(text, m.end())
        if end:
            ranges.append((m.start(), end.start()))
    if problem:
        known = {re.sub(r"\s+", "", l) for l in problem.split("\n")}
        pos = 0
        for line in text.split("\n"):
            bare = re.sub(r"\s+", "", line)
            if len(bare) >= 25 and bare in known:
                ranges.append((pos, pos + len(line)))
            pos += len(line) + 1
    return _mask_ranges(text, ranges)


def _mask_ranges(text, ranges):
    out = list(text)
    for s, e in ranges:
        for i in range(s, min(e, len(out))):
            if out[i] != "\n":
                out[i] = " "
    return "".join(out)


def _math_segments(t):
    """$…$，$$…$$，\\(…\\)，\\[…\\] を拾う。戻り値は ([(開始, 終了, 種類, 中身)], [(種類, 位置)])。"""
    segs, problems = [], []
    n, i = len(t), 0
    state, start, body_start = None, 0, 0

    def blank_follows(pos):
        j = pos + 1
        while j < n and t[j] in " \t":
            j += 1
        return j >= n or t[j] == "\n"

    while i < n:
        c = t[i]
        if c == "\\" and i + 1 < n:
            nxt = t[i + 1]
            if state is None and nxt in "([":
                state = "paren" if nxt == "(" else "bracket"
                start, body_start = i, i + 2
                problems.append(("paren-delim", i))
            elif (state == "paren" and nxt == ")") or (state == "bracket" and nxt == "]"):
                segs.append((start, i + 2, state, t[body_start:i]))
                state = None
            i += 2
            continue
        if c == "$":
            if t.startswith("$$", i):
                if state is None:
                    state, start, body_start = "display", i, i + 2
                    i += 2
                    continue
                if state == "display":
                    segs.append((start, i + 2, "display", t[body_start:i]))
                    state = None
                    i += 2
                    continue
            if state is None:
                state, start, body_start = "inline", i, i + 1
            elif state == "inline":
                segs.append((start, i + 1, "inline", t[body_start:i]))
                state = None
            i += 1
            continue
        if c == "\n" and state is not None and blank_follows(i):
            if state == "inline":
                problems.append(("dollar-unclosed", start))
                state = None
            elif state == "display":
                problems.append(("display-blank", i + 1))
        i += 1
    if state in ("inline", "display", "paren", "bracket"):
        problems.append(("dollar-unclosed", start))
    return segs, problems



def _in_script(body, pos):
    """body[pos] が指数・添字（^{…}，_{…}，^\\frac）の中か。"""
    j = pos - 1
    while j >= 0 and body[j] == " ":
        j -= 1
    if j >= 0 and body[j] in "^_":
        return True
    stack, k = [], 0
    while k < pos:
        ch = body[k]
        if ch == "\\":
            k += 2
            continue
        if ch == "{":
            p = k - 1
            while p >= 0 and body[p] == " ":
                p -= 1
            stack.append(p >= 0 and body[p] in "^_")
        elif ch == "}" and stack:
            stack.pop()
        k += 1
    return any(stack)



# ---------------------------------------------------------------------------------------------
# 正規化：TeX の書き方の違いと，地の文の全角・半角，改行，強調の記号をならす
# ---------------------------------------------------------------------------------------------
_TOKEN = re.compile(r"\\[A-Za-z]+\*?|\\.|%[^\n]*|\s+|\d|.", re.S)
_ALIAS = {}
for _to, _names in {
    r"\frac": "dfrac tfrac cfrac", "≦": "le leq leqq leqslant", "≧": "ge geq geqq geqslant", "<": "lt", ">": "gt",
    "≠": "ne neq", "≒": "approx fallingdotseq simeq doteq doteqdot risingdotseq approxeq", "×": "times", "·": "cdot",
    "÷": "div", "|": "lvert rvert vert", "‖": "lVert rVert Vert", r"\vec": "overrightarrow", r"\bold": "bm boldsymbol mathbf mathbfit",
    "→": "to rightarrow longrightarrow", "⇒": "Rightarrow implies Longrightarrow", "⇔": "iff Leftrightarrow Longleftrightarrow",
    "⋯": "cdots ldots dots dotsb dotsc", "'": "prime", "°": "degree", r"\varphi": "phi", r"\log": "ln",
    r"\int": "intop", r"\lfloor": "lfloor", r"\sep": "quad qquad", "±": "pm", "∓": "mp", "∞": "infty",
}.items():
    for _n in _names.split():
        _ALIAS["\\" + _n] = _to
_CHARS = {"≤": "≦", "≥": "≧", "≈": "≒", "≃": "≒", "≅": "≒", "⋅": "·", "…": "⋯", "−": "-", "–": "-", "′": "'", "∙": "·",
          "’": "'", "℃": r"°\mathrm{C}", "π": r"\pi ", "√": r"\surd ", "∫": r"\int ", "∂": r"\partial ", "ω": r"\omega ",
          "⌊": r"\lfloor ", "⌋": r"\rfloor "}
_DROP = set(r"\, \: \; \! \  \displaystyle \textstyle \scriptstyle \left \right \middle \big \Big \bigg \Bigg \bigl \Bigl "
            r"\biggl \Biggl \bigr \Bigr \biggr \Biggr \bigm \limits \nolimits \hfill \thinspace \enspace \strut \mathstrut "
            r"\, \/ \noindent".split()) | {"\\ ", "~"}
_STYLE_CMD = {r"\bold", r"\mathrm", r"\operatorname", r"\operatorname*", r"\text", r"\textrm", r"\mathit", r"\rm", r"\textnormal",
              r"\mathsf", r"\mbox", r"\hbox"}
_FUNCS = ("arcsin arccos arctan arccot sinh cosh tanh coth sin cos tan cot sec csc log exp lim max min det").split()
_FUNC_ALIAS = {"ln": "log", "Arcsin": "arcsin", "Arccos": "arccos", "Arctan": "arctan", "asin": "arcsin", "acos": "arccos",
               "atan": "arctan", "Sin": "sin", "Cos": "cos", "Tan": "tan", "Log": "log"}


def _group_end(toks, i):
    """toks[i] が { のとき，対応する } の次の位置。"""
    depth = 0
    while i < len(toks):
        if toks[i][0] == "{":
            depth += 1
        elif toks[i][0] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(toks)


def _tokens(tex):
    toks = []
    for m in _TOKEN.finditer(tex):
        t, off = m.group(), m.start()
        if t[0] == "%" and off and tex[off - 1] != "\\":
            continue
        if t.isspace() or t in _DROP:
            toks.append((" ", off))
        elif t == r"\{" or t == r"\}":
            toks.append(("(" if t == r"\{" else ")", off))   # 中括弧は数の括弧として読む
        elif t in _ALIAS:
            toks.append((_ALIAS[t], off))
        elif t in _CHARS:
            toks.append((_CHARS[t], off))
        elif len(t) == 1 and ord(t) > 0xFF00:
            toks.append((unicodedata.normalize("NFKC", t), off))
        else:
            toks.append((t, off))
    return toks


def _strip_spaces(toks):
    """空白を捨てる。数字と数字の間だけ，2つの数がつながらないように残す。"""
    out = []
    for i, (t, off) in enumerate(toks):
        if t == " ":
            nxt = next((x for x, _o in toks[i + 1:i + 8] if x != " "), "")
            if out and out[-1][0].isdigit() and nxt.isdigit():
                out.append((" ", off))
            continue
        out.append((t, off))
    return out


def _wrap_args(toks):
    """\\frac12 → \\frac{1}{2}，x^2 → x^{2}，\\sqrt3 → \\sqrt{3}，\\mathrm d → d，\\operatorname{arctan} → \\arctan"""
    out, i, n = [], 0, len(toks)

    def arg(j):
        """j から引数を1つ読む。戻り値は (波括弧なしの中身, 次の位置)。"""
        while j < n and toks[j][0] == " ":
            j += 1
        if j >= n:
            return None, j
        if toks[j][0] == "{":
            end = _group_end(toks, j)
            return _wrap_args(toks[j + 1:end - 1]), end
        if toks[j][0] in (r"\frac", r"\sqrt", r"\vec") or toks[j][0] in _STYLE_CMD:
            k = j + 1
            for _ in range(2 if toks[j][0] == r"\frac" else 1):
                _a, k = arg(k)
            return _wrap_args(toks[j:k]), k
        return [toks[j]], j + 1

    while i < n:
        t, off = toks[i]
        if t in _STYLE_CMD:
            body, j = arg(i + 1)
            if body is None:
                i += 1
                continue
            word = "".join(x for x, _o in body)
            if t == r"\bold":     # 太字1文字はベクトル，それ以外は強調
                out.extend([(r"\vec", off), ("{", off)] + body + [("}", off)] if re.fullmatch(r"[A-Za-z]", word) else body)
                i = j
                continue
            word = _FUNC_ALIAS.get(word, word)
            if word in _FUNCS:
                out.append(("\\" + word, off))
            elif word in ("d", "e", "i") and t != r"\text":
                out.append((word, off))
            elif word in ("div", "rot", "grad"):
                out.append((r"\nabla", off))
            else:
                out.append((r"\mathrm", off))
                out.append(("{", off))
                out.extend(body)
                out.append(("}", off))
            i = j
        elif t in (r"\frac", r"\sqrt", r"\vec", "^", "_"):
            out.append((t, off))
            j = i + 1
            if t == r"\sqrt" and j < n and toks[j][0] == "[":
                while j < n and toks[j][0] != "]":
                    out.append(toks[j])
                    j += 1
                if j < n:
                    out.append(toks[j])
                    j += 1
            for _ in range(2 if t == r"\frac" else 1):
                body, j = arg(j)
                if body is None:
                    break
                out.append(("{", off))
                out.extend(body)
                out.append(("}", off))
            i = j
        else:
            out.append((t, off))
            i += 1
    return out


def norm_tex(tex):
    """TeX の断片を1つの書き方に直す。戻り値は (文字列, 各文字の元の位置)。空白は除き，命令の後の英字の前だけに置く。"""
    toks = _wrap_args(_strip_spaces(_tokens(tex)))
    chars, pos = [], []
    for k, (t, off) in enumerate(toks):
        if re.match(r"\\[A-Za-z]+$", t) and k + 1 < len(toks) and re.match(r"[A-Za-z]", toks[k + 1][0]):
            t += " "
        chars.append(t)
        pos.extend([off] * len(t))
    s = "".join(chars)
    for old, new in (("^{\\circ}", "°"), ("\\circ", "°"), ("{,}", ""), ("^{°}", "°"), ("^{'}", "'"), ("{}", ""), ("} ", "}")):
        while True:
            i = s.find(old)
            if i < 0:
                break
            s = s[:i] + new + s[i + len(old):]
            pos = pos[:i] + [pos[i]] * len(new) + pos[i + len(old):]
    while True:      # \exp(x) → e^{x}，√(x) → \sqrt{x}
        hit = re.search(r"\\(?:exp|surd)\(", s)
        if not hit:
            break
        i, new = hit.start(), "e^{" if "exp" in hit.group() else r"\sqrt{"
        depth, j = 0, hit.end() - 1
        while j < len(s):
            depth += {"(": 1, ")": -1}.get(s[j], 0)
            if not depth:
                break
            j += 1
        s = s[:i] + new + s[hit.end():j] + "}" + s[j + 1:]
        pos = pos[:i] + [pos[i]] * len(new) + pos[hit.end():j] + [pos[min(j, len(pos) - 1)]] + pos[j + 1:]
    return s, pos


class Math:
    """数式1つ。s は正規化した文字列。"""

    def __init__(self, body, off, start, end, kind):
        self.raw, self.start, self.end, self.kind = body, start, end, kind
        self.s, pos = norm_tex(body)
        self.pos = [off + p for p in pos]

    def at(self, i):
        return self.pos[min(i, len(self.pos) - 1)] if self.pos else self.start


_SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻ⁿˣ₀₁₂₃₄₅₆₇₈₉", "0123456789-nx0123456789")
_BARE_RUN = re.compile(r"[A-Za-z0-9 .+\-−–×÷·⋅*=≒≈≦≧≤≥<>/^_()（）√πθλωαβ∫∂∞'′½¼⁰¹²³⁴⁵⁶⁷⁸⁹⁻ⁿˣ₀₁₂₃₄₅₆₇₈₉|]{3,}")


def bare_tex(run):
    """数式の記号を使わずに書いた式を TeX の形に直す。5C3 → {}_{5}C_{3}，x³ → x^{3}，sin x → \\sin x，½ → \\frac{1}{2}"""
    run = re.sub(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁻ⁿˣ]+", lambda k: "^{" + k.group().translate(_SUP) + "}", run)
    run = re.sub(r"[₀₁₂₃₄₅₆₇₈₉]+", lambda k: "_{" + k.group().translate(_SUP) + "}", run)
    run = run.replace("½", r"\frac{1}{2}").replace("¼", r"\frac{1}{4}").replace("√", r"\surd ").replace("（", "(").replace("）", ")")
    run = re.sub(r"\^\((-?\w+)\)", r"^{\1}", run)
    run = re.sub(r"\^(-?\d+|[a-z])", r"^{\1}", run)
    run = re.sub(r"(?<![A-Za-z0-9.])(\d+) ?([CP]) ?(\d+)(?![\d.])", r"{}_{\1}\\mathrm{\2}_{\3}", run)
    run = re.sub(r"(?<![A-Za-z\\])(arcsin|arccos|arctan|sinh|cosh|tanh|sin|cos|tan|log|lim)(?![A-Za-z])", r"\\\1", run)
    return run.replace("*", "×")


def bare_math(mask):
    """地の文に書かれた式（v = dx/dt，sin x ≒ x − x³/6 など）。関係記号を含むまとまりだけを拾う。"""
    out = []
    for m in _BARE_RUN.finditer(mask):
        if re.search(r"[=≒≈]", m.group()) and re.search(r"[A-Za-z0-9]", m.group()):
            obj = Math(bare_tex(m.group()), m.start(), m.start(), m.end(), "bare")
            obj.pos = [m.start()] * max(1, len(obj.s))
            obj.raw = m.group().strip()
            out.append(obj)
    return out


def norm_prose(text, segments):
    """地の文を1本の文字列にする。数式は ◇，空白と強調の記号は除き，段落の中の改行はつなぐ。"""
    out, pos = [], []
    seg = {s: e for s, e, _k, _b in segments}
    i, n = 0, len(text)
    while i < n:
        if i in seg:
            out.append("◇")
            pos.append(i)
            i = seg[i]
            continue
        c = text[i]
        if c == "\n":
            j = i + 1
            while j < n and text[j] in " \t　":
                j += 1
            if j < n and (text[j] == "\n" or re.match(r"[-*+#|]\s|\*\*|#|\d+\.\s|\|", text[j:j + 4])) and (not out or out[-1] != "\n"):
                out.append("\n")
                pos.append(i)
        elif c not in " \t　*":
            for ch in unicodedata.normalize("NFKC", c) if c not in "…，：（）；℃⋯" + CIRCLED else c:
                out.append(ch)
                pos.append(i)
        i += 1
    return "".join(out), pos


def word_re(pattern):
    """語の規則。別の語の一部（周波数の中の波数，など）に当たらないように，前の文字の種類で区切る。"""
    kanji, kata = r"(?<![一-龠々])", r"(?<![ァ-ヶー])"

    def guard(p):
        c = re.sub(r"^[(?:\[]+", "", p)[:1]
        return (kanji if re.match(r"[一-龠]", c) else kata if re.match(r"[ァ-ヶ]", c) else r"(?<![A-Za-z])") + p

    return re.compile("|".join(guard(p) for p in _split_alt(pattern)))


def _split_alt(pattern):
    """括弧の外の | で分ける。"""
    parts, depth, cur = [], 0, ""
    for ch in pattern:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "|" and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    return parts + [cur]


# ---------------------------------------------------------------------------------------------
# 正規化した数式の値を計算する（検算のため）。読めない記号が1つでもあれば Unknown にして，判定しない
# ---------------------------------------------------------------------------------------------
class Unknown(Exception):
    pass


_PREFIX = {"k": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "m": 1e-3, "c": 1e-2, "h": 1e2, "μ": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15}
# 次元は (m, kg, s, A, K, mol)
_UNIT = {
    "m": (1, (1, 0, 0, 0, 0, 0)), "g": (1e-3, (0, 1, 0, 0, 0, 0)), "s": (1, (0, 0, 1, 0, 0, 0)), "A": (1, (0, 0, 0, 1, 0, 0)),
    "K": (1, (0, 0, 0, 0, 1, 0)), "mol": (1, (0, 0, 0, 0, 0, 1)), "N": (1, (1, 1, -2, 0, 0, 0)), "J": (1, (2, 1, -2, 0, 0, 0)),
    "W": (1, (2, 1, -3, 0, 0, 0)), "Pa": (1, (-1, 1, -2, 0, 0, 0)), "Hz": (1, (0, 0, -1, 0, 0, 0)), "C": (1, (0, 0, 1, 1, 0, 0)),
    "V": (1, (2, 1, -3, -1, 0, 0)), "Ω": (1, (2, 1, -3, -2, 0, 0)), "F": (1, (-2, -1, 4, 2, 0, 0)), "H": (1, (2, 1, -2, -2, 0, 0)),
    "Wb": (1, (2, 1, -2, -1, 0, 0)), "T": (1, (0, 1, -2, -1, 0, 0)), "eV": (1.602e-19, (2, 1, -2, 0, 0, 0)),
    "L": (1e-3, (3, 0, 0, 0, 0, 0)), "min": (60, (0, 0, 1, 0, 0, 0)), "h": (3600, (0, 0, 1, 0, 0, 0)),
    "rad": (1, (0, 0, 0, 0, 0, 0)), "atm": (1.013e5, (-1, 1, -2, 0, 0, 0)), "cal": (4.19, (2, 1, -2, 0, 0, 0)),
    "Wh": (3600, (2, 1, -2, 0, 0, 0)), "t": (1e3, (0, 1, 0, 0, 0, 0)), "Bq": (1, (0, 0, -1, 0, 0, 0)),
}
_NODIM = (0, 0, 0, 0, 0, 0)


def parse_unit(text):
    """"m/s^{2}"，"J/(mol·K)" などを (SI への倍率, 次元) にする。単位でなければ None。"""
    text = text.replace(r"\Omega", "Ω").replace(r"\mu", "μ").replace("µ", "μ").replace("ℓ", "L").replace(" ", "").replace("ℓ", "L")
    text = re.sub(r"\^\{(-?\d+)\}", r"^\1", text).replace("²", "^2").replace("³", "^3").replace("×", "·").replace("*", "·")
    if not text:
        return None
    factor, dims, sign, depth_sign = 1.0, [0] * 6, 1, []
    for tok in re.findall(r"[A-Za-zμΩ]+(?:\^-?\d+)?|[()/·]|.", text):
        if tok == "/":
            sign = -1
        elif tok == "(":
            depth_sign.append(sign)
        elif tok == ")":
            if not depth_sign:
                return None
            depth_sign.pop()
            sign = 1
        elif tok == "·":
            sign = depth_sign[-1] if depth_sign else 1
        else:
            m = re.fullmatch(r"([A-Za-zμΩ]+)(?:\^(-?\d+))?", tok)
            if not m:
                return None
            name, power = m.group(1), int(m.group(2) or 1) * sign
            if name in _UNIT:
                f, d = _UNIT[name]
            elif len(name) > 1 and name[0] in _PREFIX and name[1:] in _UNIT and name[1:] not in ("min", "h", "t", "rad", "atm"):
                f, d = _UNIT[name[1:]]
                f *= _PREFIX[name[0]]
            else:
                return None
            factor *= f ** power
            dims = [a + b * power for a, b in zip(dims, d)]
    return factor, tuple(dims)


_UNIT_RUN = re.compile(
    r"(?:\\(?:mathrm|text)\{(?:[^{}]|\{[^{}]*\})*\}|\\Omega ?|Ω)(?:\^\{-?\d+\})?(?:[/·]?(?:\\(?:mathrm|text)\{(?:[^{}]|\{[^{}]*\})*\}|\\Omega ?)(?:\^\{-?\d+\})?)*")


def unit_text(run):
    run = re.sub(r"\\(?:mathrm|text)\{((?:[^{}]|\{[^{}]*\})*)\}", r"\1", run)
    return run.strip().strip("[]()")


class Q:
    """数。v は書いた数字どおりの値，si は単位の倍率を掛けた値，dims は次元（単位が無ければ None）。"""
    __slots__ = ("v", "si", "dims")

    def __init__(self, v, si=None, dims=None):
        self.v, self.si, self.dims = v, v if si is None else si, dims


def _mul(a, b, sign=1):
    if sign < 0 and (b.v == 0 or b.si == 0):
        raise Unknown("0で割る")
    dims = None
    if a.dims is not None or b.dims is not None:
        dims = tuple(x + sign * y for x, y in zip(a.dims or _NODIM, b.dims or _NODIM))
    return Q(a.v * b.v, a.si * b.si, dims) if sign > 0 else Q(a.v / b.v, a.si / b.si, dims)


_GREEK = r"\\(?:alpha|beta|gamma|delta|varepsilon|epsilon|theta|lambda|mu|nu|rho|sigma|tau|varphi|omega|psi|chi|eta|kappa|Delta|Phi|Psi|Omega|ell)"
_VAR = re.compile(r"(?:" + _GREEK + r" ?|[A-Za-z])(?:_\{(?:[A-Za-z0-9]+|\\mathrm\{[A-Za-z]+\})\})?")
_FUNC_RE = re.compile(r"\\(sin|cos|tan|log|exp|sinh|cosh|tanh|arcsin|arccos|arctan) ?")
_COMB = re.compile(r"(?:_|\^)\{([^{}]*)\}(?:\\mathrm\{)?([CPH])\}?_\{([^{}]*)\}")


def _dx_out(s):
    """\\int\\frac{dx}{x(x+1)} → \\int\\frac{1}{x(x+1)}dx"""
    m = re.search(r"\\frac\{([^{}]*)(d[a-z])\}\{", s)
    if not m:
        return s
    depth, j = 1, m.end()
    while j < len(s) and depth:
        depth += {"{": 1, "}": -1}.get(s[j], 0)
        j += 1
    return s[:m.start()] + r"\frac{" + (m.group(1) or "1") + "}{" + s[m.end():j] + m.group(2) + s[j:]


class Eval:
    """再帰下降で値を求める。env は文字の値，approx は √3=1.73 のように問題や答案が与えた近似値。"""

    def __init__(self, s, env=None, approx=None, shift=None, gauss=False):
        s = re.sub(r"\\[dt]?binom\{([^{}]*)\}\{([^{}]*)\}", r"_{\1}\\mathrm{C}_{\2}", s)
        if r"\int" in s:
            s = _dx_out(s)
        self.s, self.i, self.n = s, 0, len(s)
        self.env, self.approx, self.shift, self.gauss = env or {}, approx or {}, shift or {}, gauss
        self.bars = 0

    def run(self):
        q = self.expr()
        if self.i != self.n:
            raise Unknown(self.s[self.i:self.i + 12])
        if isinstance(q.v, complex) or q.v != q.v or abs(q.v) == float("inf"):
            raise Unknown("値")
        return q

    def peek(self, t):
        return self.s.startswith(t, self.i)

    def take(self, t):
        if self.s.startswith(t, self.i):
            self.i += len(t)
            return True
        return False

    def group(self):
        """{…} を1つ読み，値を返す。"""
        if not self.take("{"):
            raise Unknown("{")
        q = self.expr()
        if not self.take("}"):
            raise Unknown("}")
        return q

    def raw_group(self, open_="{", close="}"):
        if not self.peek(open_):
            raise Unknown(open_)
        depth, j = 0, self.i
        while j < self.n:
            if self.s[j] == open_:
                depth += 1
            elif self.s[j] == close:
                depth -= 1
                if depth == 0:
                    body = self.s[self.i + 1:j]
                    self.i = j + 1
                    return body
            j += 1
        raise Unknown(close)

    def sub(self, s, env=None):
        return Eval(s, env if env is not None else self.env, self.approx, self.shift, self.gauss).run()

    def expr(self):
        sign = -1 if self.take("-") else 1
        self.take("+")
        q = self.term()
        q = Q(sign * q.v, sign * q.si, q.dims)
        while self.i < self.n and self.s[self.i] in "+-":
            op = 1 if self.s[self.i] == "+" else -1
            self.i += 1
            r = self.term()
            if q.dims != r.dims and q.dims is not None and r.dims is not None:
                raise Unknown("次元の違う和")
            same = (q.dims is None) == (r.dims is None)
            q = Q(q.v + op * r.v, q.si + op * r.si if same else q.v + op * r.v, q.dims if q.dims is not None else r.dims)
        return q

    def term(self):
        q, slash = self.factor(), False
        while self.i < self.n:
            c = self.s[self.i]
            if c in "×·":
                self.i += 1
                q = _mul(q, self.signed())
            elif c in "÷/":
                self.i += 1
                q, slash = _mul(q, self.signed(), -1), True
            elif c in "+-)}]," or (c == "|" and self.bars):
                break
            else:
                if slash:
                    raise Unknown("1/2x の形は読み方が決まらない")
                q = _mul(q, self.factor())
        return q

    def signed(self):
        if self.take("-"):
            q = self.factor()
            return Q(-q.v, -q.si, q.dims)
        return self.factor()

    def factor(self):
        q = self.atom()
        while self.i < self.n:
            c = self.s[self.i]
            if c == "!":
                self.i += 1
                if q.v < 0 or q.v != int(q.v) or q.v > 170:
                    raise Unknown("!")
                q = Q(float(math.factorial(int(q.v))))
            elif c == "°":
                self.i += 1
                if self.peek(r"\mathrm{C}") or self.peek("C"):
                    raise Unknown("℃")
                q = Q(q.v * math.pi / 180)
            elif c == "^":
                self.i += 1
                p = self.group()
                if p.dims is not None:
                    raise Unknown("指数の単位")
                try:
                    v, si = q.v ** p.v, q.si ** p.v
                except (OverflowError, ZeroDivisionError, ValueError):
                    raise Unknown("累乗")
                if isinstance(v, complex):
                    raise Unknown("累乗")
                q = Q(v, si, None if q.dims is None else tuple(d * p.v for d in q.dims))
            elif c in "\\Ω" and self.unit(q):
                q = self.unit_q
            else:
                break
        return q

    def unit(self, q):
        m = _UNIT_RUN.match(self.s, self.i)
        prev = self.s[self.i - 1] if self.i else ""
        if not m or not (prev.isdigit() or prev in ")}⋯"):
            return False
        u = parse_unit(unit_text(m.group()))
        if u is None:
            raise Unknown("単位")
        self.i = m.end()
        self.unit_q = _mul(q, Q(1.0, u[0], u[1]))
        return True

    def number(self):
        m = re.compile(r"\d+(?:\.\d+)?").match(self.s, self.i)
        self.i = m.end()
        if self.peek(" ") or self.peek("_") or self.peek(":"):
            raise Unknown("数")
        self.take("⋯")
        if self.i < self.n and self.s[self.i].isdigit():
            raise Unknown("数")
        return Q(float(m.group()) + self.shift.get(m.group(), 0.0))

    def atom(self):
        if self.i >= self.n:
            raise Unknown("終わり")
        s, c = self.s, self.s[self.i]
        if c.isdigit():
            return self.number()
        m = _COMB.match(s, self.i)
        if m:
            self.i = m.end()
            n, r = self.sub(m.group(1)).v, self.sub(m.group(3)).v
            if n != int(n) or r != int(r) or n < 0 or r < 0 or n > 400:
                raise Unknown("C")
            n, r = int(n), int(r)
            if m.group(2) == "H":
                n = n + r - 1
            if r > n:
                return Q(0.0)
            v = math.factorial(n) // math.factorial(n - r)
            return Q(float(v if m.group(2) == "P" else v // math.factorial(r)))
        if c == "{":
            return self.group()
        if c in "([":
            return self.paren(c)
        if c == "|":
            self.i += 1
            self.bars += 1
            q = self.expr()
            self.bars -= 1
            if not self.take("|"):
                raise Unknown("|")
            return Q(abs(q.v), abs(q.si), q.dims)
        if self.take(r"\frac"):
            a = self.group()
            return _mul(a, self.group(), -1)
        if self.take(r"\sqrt"):
            k = 2.0
            if self.peek("["):
                k = self.sub(self.raw_group("[", "]")).v
            key = r"\sqrt{" + s[self.i + 1:s.find("}", self.i)] + "}"
            q = self.group()
            if k == 2.0 and key in self.approx:
                return Q(self.approx[key])
            if q.v < 0 or k == 0:
                raise Unknown("√")
            return Q(q.v ** (1 / k), q.si ** (1 / k), None if q.dims is None else tuple(d / k for d in q.dims))
        if self.take(r"\surd"):
            self.take(" ")
            m = re.compile(r"\d+(?:\.\d+)?").match(s, self.i)
            if not m:
                raise Unknown("√")
            self.i = m.end()
            return Q(self.approx.get(r"\sqrt{" + m.group() + "}", math.sqrt(float(m.group()))))
        if c == "\\" and re.match(r"\\pi(?![A-Za-z])", s[self.i:]):
            self.i += 3
            self.take(" ")
            return Q(self.approx.get(r"\pi", math.pi))
        m = _FUNC_RE.match(s, self.i)
        if m:
            self.i = m.end()
            return self.function(m.group(1))
        if self.take(r"\int"):
            return self.integral()
        if self.take(r"\sum"):
            return self.summation()
        m = _VAR.match(s, self.i)
        if m:
            name = m.group().replace(" ", "")
            if name == "e" and "e" not in self.env and s.startswith("^", m.end()):
                self.i = m.end()
                return Q(math.e)
            if name in self.env and s[m.end():m.end() + 1] not in ("'", "_"):
                if s[m.end():m.end() + 1] == "(" and name in ("f", "g", "h", "F", "G", "P", "E", "V"):
                    raise Unknown("関数")
                self.i = m.end()
                return Q(self.env[name])
        raise Unknown(s[self.i:self.i + 12])

    def paren(self, c):
        close = ")" if c == "(" else "]"
        start = self.i
        body = self.raw_group(c, close)
        m = re.compile(r"_\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}\^").match(self.s, self.i)
        if c == "[" and m:     # [F(x)]_{a}^{b}
            self.i = m.end()
            lo, hi = self.sub(m.group(1)).v, self.group().v
            names = free_vars(body) - set(self.env)
            if len(names) != 1:
                raise Unknown("原始関数の変数")
            x = names.pop()
            return Q(self.sub(body, dict(self.env, **{x: hi})).v - self.sub(body, dict(self.env, **{x: lo})).v)
        if "," in body or not body:
            raise Unknown("組")
        if self.peek("_"):
            raise Unknown("添字つきの括弧")
        if c == "[" and self.gauss and (start == 0 or self.s[start - 1].isdigit() or self.s[start - 1] in "+-×·("):
            return Q(float(math.floor(self.sub(body).v + 1e-12)))
        inner = Eval(body, self.env, self.approx, self.shift, self.gauss)
        return inner.run()

    def arg(self):
        """関数の引数。(…) か，文字・数・分数・π の積。"""
        if self.peek("("):
            return self.paren("(").v
        if self.peek("|"):
            return self.atom().v
        v, got = 1.0, False
        while self.i < self.n:
            if not (self.s[self.i].isalnum() or re.match(r"\\(?:frac|sqrt|pi|surd)(?![A-Za-z])|" + _GREEK, self.s[self.i:])) \
                    or (got and _COMB.match(self.s, self.i)):
                break
            v, got = v * self.factor().v, True
        if not got:
            raise Unknown("引数")
        return v

    def function(self, name):
        power, base, start = 1.0, None, self.i
        if name == "log":
            if self.take("_"):
                base = self.group().v
            elif self.env.get("常用対数"):
                raise Unknown("底")
        if self.take("^"):
            power = self.group().v
            if power == -1:
                raise Unknown("逆関数")
        x = self.arg()
        key = "\\" + name + self.s[start:self.i].replace("{", "").replace("}", "")
        if key in self.approx:
            return Q(self.approx[key] ** power)
        try:
            if name == "log":
                if x <= 0 or (base is not None and (base <= 0 or base == 1)):
                    raise Unknown("真数")
                v = math.log(x) if base is None else math.log(x) / math.log(base)
            elif name in ("sin", "cos", "tan"):
                v = self.trig(name, x)
            else:
                v = getattr(math, {"arcsin": "asin", "arccos": "acos", "arctan": "atan"}.get(name, name))(x)
            return Q(v ** power)
        except (ValueError, OverflowError, ZeroDivisionError):
            raise Unknown(name)

    def trig(self, name, x):
        deg = round(math.degrees(x), 9) % 360
        root = {30: 3, 60: 3, 45: 2}.get(min(deg % 180, 180 - deg % 180))
        v = getattr(math, name)(x)
        if name == "tan" and abs(math.cos(x)) < 1e-12:
            raise Unknown("tan")
        key = r"\sqrt{%s}" % root
        if root and key in self.approx and abs(abs(v) - 0.5) > 1e-9 and abs(abs(v) - 1) > 1e-9:
            v *= self.approx[key] / math.sqrt(root)
        return v

    def integral(self):
        if not self.take("_"):
            raise Unknown("不定積分")
        lo = self.group().v
        if not self.take("^"):
            raise Unknown("∫")
        hi = self.group().v
        depth, j = 0, self.i
        while j < self.n:
            ch = self.s[j]
            depth += (ch in "{([") - (ch in "})]")
            if depth < 0:
                raise Unknown("∫")
            m = re.compile(r"d(" + _GREEK + r"|[a-zA-Z])(?![A-Za-z_(^])").match(self.s, j) if ch == "d" and depth == 0 else None
            if m:
                break
            j += 1
        else:
            raise Unknown("dx")
        body, x = self.s[self.i:j] or "1", m.group(1)
        self.i = m.end()
        self.take(" ")
        total, panels = 0.0, 12
        for k in range(panels):     # ガウス・ルジャンドル5点
            a, b = lo + (hi - lo) * k / panels, lo + (hi - lo) * (k + 1) / panels
            for t, w in ((0.0, 0.5688888888888889), (0.5384693101056831, 0.47862867049936647), (0.906179845938664, 0.23692688505618908)):
                for sgn in ((1, -1) if t else (1,)):
                    total += w * (b - a) / 2 * self.sub(body, dict(self.env, **{x: (a + b) / 2 + sgn * t * (b - a) / 2})).v
        return Q(total)

    def summation(self):
        m = re.compile(r"_\{([a-z])=(-?\d+)\}\^").match(self.s, self.i)
        if not m:
            raise Unknown("Σ")
        self.i = m.end()
        hi = self.group().v
        start = self.i
        self.env = dict(self.env, **{m.group(1): float(m.group(2))})
        self.term()
        body = self.s[start:self.i]
        if hi != int(hi) or hi - int(m.group(2)) > 1000:
            raise Unknown("Σ")
        return Q(sum(self.sub(body, dict(self.env, **{m.group(1): float(k)})).v for k in range(int(m.group(2)), int(hi) + 1)))


def free_vars(s):
    """正規化した式に出てくる文字（関数名・単位・e^ の e・積分変数の d を除く）。"""
    s = re.sub(r"\\(?:mathrm|text)\{[^{}]*\}", " ", s)
    s = re.sub(r"\\int(.*?)d(" + _GREEK + r"|[a-zA-Z])(?![A-Za-z_(^])", lambda m: m.group(1).replace(m.group(2), "1"), s)
    s = re.sub(r"\\sum_\{([a-z])=(.*)", lambda m: m.group(2).replace(m.group(1), "1"), s)
    s = re.sub(r"\\(?:frac|sqrt|pi|sin|cos|tan|log|exp|int|sum|lim|sinh|cosh|tanh|vec)(?![A-Za-z])", " ", s)
    names = {m.group().replace(" ", "") for m in _VAR.finditer(s)}
    return {x for x in names if not (x == "e" and re.search(r"(?<![A-Za-z])e\^", s))}


# ---------------------------------------------------------------------------------------------
# 等号・不等号の鎖：A=B=C を [(None, A), ("=", B), ("=", C)] に分ける
# ---------------------------------------------------------------------------------------------
_REL = "=≒<>≦≧≠"
_JP = r"\\(?:mathrm|text)\{[^{}]*[ぁ-んァ-ヶ一-龠][^{}]*\}"


def _top_split(s, seps):
    """括弧の外にある区切りで分ける。戻り値は [(区切り, 中身, 開始位置)]。"""
    out, depth, start, sep, i = [], 0, 0, "", 0
    while i < len(s):
        c = s[i]
        if c in "{([":
            depth += 1
        elif c in "})]":
            depth = max(0, depth - 1)
        elif depth == 0:
            hit = next((x for x in seps if s.startswith(x, i)), None)
            if hit:
                out.append((sep, s[start:i], start))
                sep, start = hit, i + len(hit)
                i = start
                continue
        i += 1
    out.append((sep, s[start:], start))
    return out


def chains(m):
    """数式1つから鎖を取り出す。[[(関係記号, 式, Math.s の中の位置), …], …]"""
    s, result = m.s, []
    blocks = [(0, s)]
    for env in ("cases", "array", "pmatrix", "bmatrix", "vmatrix", "matrix"):
        nxt = []
        for off, b in blocks:
            parts = re.split(r"(\\begin\{" + env + r"\}(?:\{[^{}]*\})?|\\end\{" + env + r"\})", b)
            inside, pos = False, off
            for p in parts:
                if p.startswith(r"\begin{" + env):
                    inside = True
                elif p.startswith(r"\end{" + env):
                    inside = False
                elif p and (not inside or env == "cases"):
                    nxt.append((pos, p))
                pos += len(p)
        blocks = nxt
    for off, block in blocks:
        prev, pos = None, off
        for row in re.split(r"(\\\\(?:\[[^\[\]]*\])?)", block):
            here = pos
            pos += len(row)
            if row.startswith(r"\\") and not row.startswith(r"\\b"):
                continue
            row = re.sub(r"\\(?:begin|end)\{(?:aligned|gathered|split|align\*?|equation\*?|gather\*?)\}", lambda k: " " * len(k.group()), row)
            row = re.sub(r"(?<![\d.,])(\d{1,3})((?:,\d{3})+)(?![\d,])", lambda k: (k.group().replace(",", "") + " " * k.group().count(",")), row)
            row = re.sub(_JP, lambda k: "⇒" + " " * (len(k.group()) - 1), row.replace("&", " "))
            for n, (_sep, part, p0) in enumerate(_top_split(row, (",", ";", r"\sep", "⇒", "⇔", "→", r"\equiv", r"\Rightarrow"))):
                if len(_top_split(part, (":",))) > 1:      # 比 a:b=2:3 は等式の鎖ではない
                    prev = None
                    continue
                chain = []
                for rel, expr, p1 in _top_split(part, tuple(_REL)):
                    lead = len(expr) - len(expr.lstrip())
                    chain.append((rel or None, _tidy(expr), here + p0 + p1 + lead))
                if n == 0 and chain and not chain[0][1] and len(chain) > 1:
                    if prev:
                        chain = [(None, prev[-1][1], prev[-1][2])] + chain[1:]
                        chain[0] = chain[0] + ("cont",)
                    else:
                        chain = chain[1:]
                if chain and chain[-1][1]:
                    result.append(chain)
                    prev = chain
    return result


def _tidy(expr):
    expr = expr.strip()
    expr = re.sub(r"[\[(](" + _UNIT_RUN.pattern + r")[\])]$", r"\1", expr)
    expr = re.sub(r"(?<=.)\((?=[^()]*[=<>≦≧≠])[^()]*\)$", "", expr)
    return expr.rstrip(".。")


_LIT = re.compile(r"(-?)(\d+)(?:\.(\d+))?(?:×10\^\{(-?\d+)\})?(⋯?)")


def literal(expr):
    """1つの数（単位つきでもよい）なら (末位の大きさ, 小数か, 打ち切りか, 有効数字, 単位の文字列)。"""
    m = _LIT.match(expr)
    if not m:
        return None
    rest = expr[m.end():]
    if rest and not _UNIT_RUN.fullmatch(rest):
        return None
    whole, frac, exp = m.group(2), m.group(3), int(m.group(4) or 0)
    if frac is not None:
        ulp = 10.0 ** (-len(frac))
        digits = len((whole + frac).lstrip("0"))
    else:
        zeros = len(whole) - len(whole.rstrip("0")) if whole.strip("0") else 0
        ulp = 10.0 ** zeros
        digits = None if zeros else len(whole.lstrip("0"))
    return ulp * 10.0 ** exp, frac is not None or bool(m.group(4)), bool(m.group(5)), digits, unit_text(rest) if rest else ""


_DEFAULT_APPROX = [
    {r"\pi": 3.14, r"\sqrt{2}": 1.41, r"\sqrt{3}": 1.73, r"\sqrt{5}": 2.24},
    {r"\pi": 3.14, r"\sqrt{2}": 1.414, r"\sqrt{3}": 1.732, r"\sqrt{5}": 2.236},
    {r"\pi": 3.142, r"\sqrt{2}": 1.4, r"\sqrt{3}": 1.7, r"\sqrt{5}": 2.2},
]
_DENIED = re.compile(r"矛盾|不合理|成り立た|不適|満たさ|偽|あり得|ありえ|反する|反して|ではない|でない|とならない|等しくない|異なる|誤り")
_ASSUMED = re.compile(r"仮に|誤って|誤答")


class Checker:
    """数式の検算。"""

    def __init__(self, doc, subj):
        self.doc, self.subj = doc, subj
        text = doc.prose + doc.problem
        self.gauss = bool(re.search(r"ガウス記号|[超こ]えない最大の整数", text)) or r"\lfloor" in doc.all_math
        self.env = {"e": math.e} if subj == "math" and "離心率" not in text else {}
        if "常用対数" in text:
            self.env["常用対数"] = 1.0
        known = doc.all_math + "\n" + "\n".join(norm_tex(b)[0] for _s, _e, _k, b in _math_segments(doc.problem)[0])
        given = {}
        for m in re.finditer(r"(\\sqrt\{\d+\}|\\pi|\\log(?:_\{\d+\})?\d+(?:\.\d+)?|\\(?:sin|cos|tan)\d+°)(?:=|≒)(\d+\.\d+)", known):
            key = m.group(1) if m.group(1).startswith((r"\sqrt", r"\pi")) else m.group(1).replace("{", "").replace("}", "")
            try:        # 答案が誤って書いた近似値（√5=2.5 など）は，与えられた値とみなさない
                exact = Eval(m.group(1), {}, None, None, False).run().v
            except (Unknown, OverflowError, ZeroDivisionError, ValueError, IndexError):
                continue
            if abs(exact - float(m.group(2))) <= 1.01 * 10.0 ** -len(m.group(2).split(".")[1]):
                given[key] = float(m.group(2))
        self.modes = [{}] + ([given] if given else []) + [dict(d, **given) for d in _DEFAULT_APPROX]
        self.rounded = {}
        self.chains = [(m, c) for m in doc.math for c in chains(m)] + self._bare()
        # 丸めた値。≒ や「約」の後の数と，それを使って出した数は，丸める前の値と末位がずれうる
        for num in re.findall(r"(?:≒|約)-?(\d+(?:\.\d+)?)", doc.all_math + "\n" + doc.prose):
            self.rounded[num] = 1.0
        for _ in range(2):
            for _m, chain in self.chains:
                for (_r, A, _p, *_), (rel, B, _q, *_t) in zip(chain, chain[1:]):
                    if rel == "=" and literal(B) and "." in B and set(re.findall(r"\d+(?:\.\d+)?", A)) & set(self.rounded):
                        self.rounded[_LIT.match(B).group(2) + "." + (_LIT.match(B).group(3) or "")] = 1.0

    def _bare(self):
        """数式の記号を使わず，地の文に書いた計算（2×1.18×0.60≒1.41 など）。"""
        out = []
        pat = re.compile(r"(?<![A-Za-z0-9.,+\-−×÷=≒/^_)）$◇])[0-9(（√π](?:[0-9.×÷+\-−=≒≈()（）√π/²³^½ ]|(?<=\d)[CP](?=\d)|(?<=\d),(?=\d{3}(?!\d))|\*(?!\*))*[=≒≈] ?[-−]?[0-9](?:[0-9.]|,(?=\d{3}(?!\d)))*(?:/[0-9]+)?(?:×10[⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+)?(?![A-Za-z(（×÷+\-−/^²³$√π◇0-9.])")
        for m in pat.finditer(self.doc.math_mask):
            if not re.search(r"[×÷+\-−/√π²³^CP½]", re.split("[=≒≈]", m.group())[0].lstrip("-−")):      # 「問1=10点」は計算でない
                continue
            obj = Math(bare_tex(m.group()), m.start(), m.start(), m.end(), "bare")
            obj.pos = [m.start()] * max(1, len(obj.s))
            out += [(obj, c) for c in chains(obj)]
        return out

    def value(self, expr, approx=None, shift=None, env=None):
        return Eval(expr, env if env is not None else self.env, approx, shift, self.gauss).run()

    # --- 2つの数の比較
    def _tol(self, a, b, rel, A, B, sa=1.0, sb=1.0):
        """許す差。sa，sb は A，B の末位を，比べている単位に直す倍率。"""
        if 0 in (a, b) and abs(a - b) < 1e-12:      # sinπ=0 の計算誤差
            return 1e-12
        la, lb = literal(A), literal(B)
        la, lb = la and (la[0] * abs(sa),) + la[1:], lb and (lb[0] * abs(sb),) + lb[1:]
        if rel == "=" and not re.search(r"\d\.\d|⋯", A + B):
            if self.subj == "physics" and (la is None) != (lb is None) and re.search(r"\\(?:pi|sqrt|sin|cos|tan|surd)", A + B):
                return 0.5 * (la or lb)[0]
            return (1e-4 if r"\int" in A + B else 1e-9) * max(abs(a), abs(b), 1e-300)
        if rel == "=":      # 等号なら，末尾の 0 は上から2桁までを有効とみる（20 は 22 を丸めた値ではない）
            la, lb = (x and (min(x[0], abs(k) * 10.0 ** max(0, len(_LIT.match(e).group(2)) - 2)),) + x[1:]
                      if x and x[3] is None and not _LIT.match(e).group(4) else x for x, e, k in ((la, A, sa), (lb, B, sb)))
        tol = 0.0
        for lit, other in ((lb, la), (la, lb)):
            if lit and (lit[1] or rel == "≒" or self.subj == "physics"):
                tol = max(tol, lit[0] * (1.0 if lit[2] else 0.5))
            elif lit and other is None:
                return 1e-9 * max(abs(a), abs(b), 1e-300)
        if not la and not lb:
            tol = (0.1 if rel == "≒" else 0.006) * max(abs(a), abs(b))
        if rel == "≒" and any(re.fullmatch(r"10\^\{-?\d+\}", x) for x in (A, B)):     # 2^10≒10^3 のような桁の見積もり
            tol = max(tol, 0.5 * max(abs(a), abs(b)))
        return tol * (1 + 1e-9) + 1e-12 * max(abs(a), abs(b))

    def _pairs(self, qa, qb):
        """単位の倍率を掛ける・掛けないの組み合わせ。両方に単位があれば SI でそろえて比べる。"""
        ra, rb = (q.si / q.v if q.v else 1.0 for q in (qa, qb))
        if qa.dims is not None and qb.dims is not None and qa.dims == qb.dims:
            return [(qa.si, qb.si, ra, rb)]
        return [(qa.v, qb.v, 1.0, 1.0), (qa.si, qb.si, ra, rb), (qa.v, qb.si, 1.0, rb), (qa.si, qb.v, ra, 1.0)]

    def judge(self, A, rel, B, final):
        """合えば None。合わなければ (規則, 左の値, 右の値)。読めなければ None。"""
        first = None
        for approx in self.modes:
            try:
                qa, qb = self.value(A, approx), self.value(B, approx)
            except (Unknown, RecursionError, OverflowError, ZeroDivisionError, IndexError):
                return None
            first = first or (qa, qb)
            la, lb = literal(A), literal(B)
            if la and lb and la[4] and lb[4] and qa.dims != qb.dims and rel in "=≒":
                return None if {(0, 1, 0, 0, 0, 0), (2, 1, -2, 0, 0, 0)} == {qa.dims, qb.dims} else ("unit-equation", qa.v, qb.v)
            if rel in "=≒":
                if any(abs(a - b) <= self._tol(a, b, rel, A, B, sa, sb) for a, b, sa, sb in self._pairs(qa, qb)):
                    if approx == self.modes[0] and lb and abs(qa.v - qb.v) > 1e-12 * abs(qb.v):
                        self.rounded[_LIT.match(B).group().split("×")[0].lstrip("-")] = lb[0]
                    return None
            else:
                a, b = (qa.si, qb.si) if qa.dims is not None and qa.dims == qb.dims else (qa.v, qb.v)
                eps = 1e-9 * max(abs(a), abs(b), 1.0)
                if {"<": a < b - eps, ">": a > b + eps, "≦": a <= b + eps, "≧": a >= b - eps, "≠": abs(a - b) > eps}[rel]:
                    return None
                if rel != "≠" and abs(a - b) < 0.01 * max(abs(a), abs(b)) and re.search(r"\d\.\d", A + B):
                    return None
        if not final or re.search(r"\d\\frac\{\d+\}\{\d+\}", A + " " + B):     # 3\frac{1}{2} は帯分数とも積とも読める
            return None
        qa, qb = first
        if rel not in "=≒":
            return "calc", qa.v, qb.v
        tol = self._tol(qa.v, qb.v, rel, A, B)
        slack = 0.0
        for expr, q in ((A, qa), (B, qb)):
            if expr is B and literal(B):
                continue
            for num in set(re.findall(r"\d+(?:\.\d+)?", expr)) & set(self.rounded):
                half = 0.5 * 10.0 ** (-len(num.split(".")[1])) if "." in num else 0.5
                try:
                    slack += max(abs(self.value(expr, None, {num: sg * half}).v - q.v) for sg in (1, -1))
                except (Unknown, OverflowError, ZeroDivisionError):
                    pass
        if slack and abs(qa.v - qb.v) <= tol + slack * 1.0001:
            return "calc-rounded", qa.v, qb.v
        if self.subj == "physics" and qa.v * qb.v > 0:
            k = round(math.log10(qa.v / qb.v))
            if k and abs(qa.v / 10.0 ** k - qb.v) <= tol + slack:
                return "calc-scale", qa.v, qb.v
        return "calc", qa.v, qb.v

    def denied(self, m):
        before, after = self.doc.prose_at(m.start, m.end, 30, 30)
        sentence = after.split("。")[0]
        if len(sentence) < 3:
            sentence = after[:30]
        return bool(_DENIED.search(sentence) or _ASSUMED.search(before.split("。")[-1]))

    def arithmetic(self):
        for final in (False, True):
            for m, chain in self.chains:
                for (_r, A, _p, *_), (rel, B, pos, *_rest) in zip(chain, chain[1:]):
                    if rel is None or not A or not B or len(A) > 300 or len(B) > 300 or not re.search(r"\d", A + B):
                        continue
                    if A == B and rel in "=≒≦≧":
                        continue
                    if "±" in A and "±" in B and "∓" not in A + B:      # 複号同順。+ どうしか，+ と − のどちらかで合えばよい
                        hit = self.judge(A.replace("±", "+"), rel, B.replace("±", "+"), final) \
                            and self.judge(A.replace("±", "+"), rel, B.replace("±", "-"), final)
                    else:
                        hit = self.judge(A, rel, B, final)
                    if hit and not self.denied(m):
                        rid, a, b = hit
                        show = "" if rid == "unit-equation" else "（左側 {:.6g}，右側 {:.6g}）".format(a, b)
                        self.doc.add(rid, self.doc.line_of(m.at(pos)), _show(A) + rel + _show(B), why=RULES[rid][2] + show)

    # --- 文字式
    def _env(self, names, trial):
        base = (0.37, 1.63, 2.71, -0.58, -1.9, 4.2)[trial]
        env = dict(self.env)
        for k, x in enumerate(sorted(names)):
            env[x] = float(trial + 1 + k) if x[0] in "klmnN" and len(x) == 1 else base + 0.131 * k
        return env

    def names(self, expr):
        out = free_vars(expr) - {"常用対数"}
        return out - {"e"} if "e" in self.env else out

    def differs(self, f, g, names, need=3, rel=1e-6):
        """すべての点で値が違えば True。1つでも合えば False。評価できる点が足りなければ None。"""
        ok = 0
        for trial in range(6):
            env = self._env(names, trial)
            try:
                a, b = f(env), g(env)
            except (Unknown, OverflowError, ZeroDivisionError, ValueError, RecursionError, IndexError):
                continue
            ok += 1
            if abs(a - b) <= rel * max(1.0, abs(a), abs(b)):
                return False
        return True if ok >= need else None

    def algebra(self):
        imaginary = r"_{i=" not in self.doc.all_math     # i は，和の番号でなければ虚数単位とみて数を入れない
        for m, chain in self.chains:
            for i in range(len(chain) - 1):
                A, (rel, B, pos) = chain[i][1], chain[i + 1][:3]
                identity = i >= 1 or len(chain[i]) > 3 or re.search(r"\\(?:sum|int)_", A)
                if rel != "=" or not identity or re.search(r"\d\.\d|≒", A + B) or len(A) > 300 or len(B) > 300:
                    continue
                na, nb = self.names(A), self.names(B)
                if na != nb or not 1 <= len(na) <= 4 or (imaginary and "i" in na):
                    continue
                if self.differs(lambda e: self.value(A, env=e).v, lambda e: self.value(B, env=e).v, na) and not self.denied(m):
                    self.doc.add("algebra", self.doc.line_of(m.at(pos)), _show(A) + "=" + _show(B))

    def derivative(self):
        defs = {}
        given = Doc(self.doc.problem)
        for m, chain in [(None, c) for k in given.math for c in chains(k)] + self.chains:
            if len(chain) < 2 or chain[1][0] != "=":
                continue
            head = re.fullmatch(r"([fghFGy])('*)(?:\(([a-z])\))?", chain[0][1])
            if not head:
                continue
            name, primes, x = head.groups()
            body = next((c[1] for c in chain[1:] if c[0] == "=" and self._readable(c[1])), None)
            if body is None:
                continue
            x = x or (sorted(self.names(body)) + ["x"])[0] if not x or len(self.names(body)) == 1 else x
            if x not in self.names(body):
                continue
            # 同じ名前の関数を何度か定めることがあるので，どの定義とも合わないときだけ出す
            bases = [b for b, v in defs.get((name, len(primes) - 1), []) if v == x]
            wrong = []
            for base in bases if primes and m else []:
                def slope(env, f=base):
                    h = 1e-5
                    return (self.value(f, env=dict(env, **{x: env[x] + h})).v - self.value(f, env=dict(env, **{x: env[x] - h})).v) / (2 * h)
                names = self.names(base) | self.names(body) | {x}
                wrong.append(self.differs(slope, lambda e: self.value(body, env=e).v, names, rel=1e-4))
            if wrong and all(wrong):
                self.doc.add("derivative", self.doc.line_of(m.at(chain[1][2])), _show(chain[0][1]) + "=" + _show(body))
            defs.setdefault((name, len(primes)), []).append((body, x))

    def _readable(self, expr):
        try:
            self.value(expr, env=self._env(self.names(expr), 1))
            return True
        except (Unknown, OverflowError, ZeroDivisionError, ValueError, RecursionError, IndexError):
            try:
                self.value(expr, env=self._env(self.names(expr), 0))
                return True
            except (Unknown, OverflowError, ZeroDivisionError, ValueError, RecursionError, IndexError):
                return False

    _THEN = re.compile(r"(?:より|から|を解くと|を解いて|であるから|だから|すなわち|ので|となるから|となり|となるので)?[,，。\n]?"
                       r"(?:よって|ゆえに|したがって|これを解いて|これを解くと|すなわち|これより)?[,，\n]?")

    def roots(self):
        by_start = {}
        for m, c in self.chains:
            by_start.setdefault(m.start, (m, []))[1].append(c)
        order = [by_start[k] for k in sorted(by_start)]
        for (m, cs), (m2, cs2) in zip(order, order[1:]):
            eq, sol = cs[-1], cs2[0]
            if len(eq) < 2 or eq[-1][0] != "=" or len(sol) != 2 or sol[1][0] != "=" or not eq[-2][1]:
                continue
            x = sol[0][1].replace(" ", "")
            A, B = eq[-2][1], eq[-1][1]
            if self.names(A) | self.names(B) != {x} or A.replace(" ", "") == x:
                continue
            gap = self.doc.prose[bisect_right(self.doc.prose_pos, m.end - 1):bisect_right(self.doc.prose_pos, m2.start - 1)]
            if not self._THEN.fullmatch(gap):
                continue
            values = [sol[1][1]] + [c[0][1] for c in cs2[1:] if len(c) == 1]
            for v in values:
                for sign in (("+", "-") if "±" in v else ("",)):
                    try:
                        r = self.value(v.replace("±", sign))
                        env = dict(self.env, **{x: r.v})
                        a, b = self.value(A, env=env).v, self.value(B, env=env).v
                    except (Unknown, OverflowError, ZeroDivisionError, ValueError, IndexError):
                        continue
                    if abs(a - b) > (0.05 if "." in v else 1e-6) * max(1.0, abs(a), abs(b)):
                        self.doc.add("root", self.doc.line_of(m2.start), _show(x) + "=" + _show(v.replace("±", sign)) + " を "
                                     + _show(A) + "=" + _show(B) + " に代入")

    def lhopital(self):
        """lim A/B = lim A'/B' の形を，値で見分ける。"""
        for m, chain in self.chains:
            for (_r, A, _p, *_), (rel, B, pos, *_q) in zip(chain, chain[1:]):
                if rel != "=" or r"\lim" not in A or r"\lim" not in B:
                    continue
                a, b = _limit(A), _limit(B)
                if not a or not b or a[0] != b[0] or not a[1].startswith(r"\frac"):
                    continue
                x, frac, after = a[0], a[1], b[1]
                ev = Eval(frac)
                ev.i = 5
                try:
                    top, bottom = ev.raw_group(), ev.raw_group()
                except Unknown:
                    continue
                if ev.i != ev.n:
                    continue
                names = self.names(frac) | {x}
                h = 1e-5

                def d(f, e):
                    return (self.value(f, env=dict(e, **{x: e[x] + h})).v - self.value(f, env=dict(e, **{x: e[x] - h})).v) / (2 * h)
                new = self.differs(lambda e: d(top, e) / d(bottom, e), lambda e: self.value(after, env=e).v, names, rel=1e-4)
                old = self.differs(lambda e: self.value(frac, env=e).v, lambda e: self.value(after, env=e).v, names, rel=1e-6)
                if new is False and old and self._always(lambda e: d(top, e) / d(bottom, e) - self.value(after, env=e).v, names):
                    self.doc.add("scope-lhopital", self.doc.line_of(m.at(pos)), _show(A) + "=" + _show(B))

    def _always(self, f, names):
        good = 0
        for trial in range(6):
            try:
                if abs(f(self._env(names, trial))) > 1e-3:
                    return False
                good += 1
            except (Unknown, OverflowError, ZeroDivisionError, ValueError, IndexError):
                pass
        return good >= 2

    def taylor(self):
        trans = re.compile(r"\\(?:sin|cos|tan|log|sqrt)(?![A-Za-z])|e\^\{[^{}]*[a-z\\]|\)\^\{(?:\\frac|-|n)")
        for m, chain in self.chains + [(m, c) for m in self.doc.bare for c in chains(m)]:
            for (_r, A, _p, *_), (rel, B, pos, *_q) in zip(chain, chain[1:]):
                if rel not in ("=", "≒"):
                    continue
                for f, p in ((A, B), (B, A)):
                    if not trans.search(f) or trans.search(p) or r"\lim" in f + p or r"\int" in f + p:
                        continue
                    names = self.names(p) & self.names(f)
                    if not names or not re.search(r"\^\{[2-9]\}", p):
                        continue
                    if re.search(r"[+-]⋯$", p) or (len(names | self.names(f)) == 1 and self._near_zero(f, p, names.pop())):
                        self.doc.add("scope-taylor", self.doc.line_of(m.at(pos)), _show(f) + rel + _show(p))
                        break

    def _near_zero(self, f, p, x):
        try:
            e = dict(self.env)
            near = [abs(self.value(f, env=dict(e, **{x: t})).v - self.value(p, env=dict(e, **{x: t})).v) for t in (0.02, -0.02)]
            far = abs(self.value(f, env=dict(e, **{x: 0.9})).v - self.value(p, env=dict(e, **{x: 0.9})).v)
            return max(near) < 1e-5 and far > 1e-6
        except (Unknown, OverflowError, ZeroDivisionError, ValueError, IndexError):
            return False


def _limit(s):
    """\\lim_{x→a}(…) を (x, 中身) にする。"""
    m = re.match(r"\\lim ?_\{([a-z]|\\theta ?)→", s)
    if not m:
        return None
    ev = Eval(s)
    ev.i = s.index("_") + 1
    try:
        ev.raw_group()
    except Unknown:
        return None
    return m.group(1).strip(), s[ev.i:]


def _show(expr):
    """正規化した式を，出力で読める短い形に戻す。"""
    for a, b in ((r"\frac", "frac"), (r"\mathrm", ""), (r"\text", ""), (r"\sqrt", "√"), (r"\pi", "π"), ("\\", ""), ("{", ""), ("}", "")):
        expr = re.sub(re.escape(a) + r"(?![A-Za-z])" if a.startswith("\\") and len(a) > 1 else re.escape(a), b, expr) if a != r"\frac" \
            else re.sub(r"\\frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", expr)
    return _one_line(expr, 40)


# ---------------------------------------------------------------------------------------------
# 範囲外の解法の疑い（名前を書かないもの）。正規化した数式と地の文を見る
# ---------------------------------------------------------------------------------------------
# (id, 科目, 正規化した数式の正規表現, 直し方の差し替え)
METHOD_MATH = [
    ("scope-lhopital", MATH, r"\\lim.{0,30}\\frac\{[^{}]*'(?:\([a-z]\))?\}\{[^{}]*'(?:\([a-z]\))?\}|\\frac\{\([^{}]*\)'\}\{\(?[^{}]*\)?'\}", None),
    ("scope-taylor", BOTH, r"\\frac\{([a-z]|\\theta ?)\^\{(\d)\}\}\{\2!\}|\\sum_\{[^{}]*\}\^\{∞\}.{0,30}\^\{[^{}]*\}\}\{[^{}]*!\}", None),
    ("scope-cross", BOTH, r"\\vec\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}(?:_\{[^{}]*\})?×\\vec", None),
    ("scope-partial", BOTH, r"\\partial|\\nabla", None),
    ("scope-partial", MATH, r"(?<![A-Za-z])[fFgL]_\{[xyz]\}(?:=0|=[^,]*=0|\([xyz],)|\([xyz](?:,[xyz])*,\\lambda ?\)", None),
    ("scope-arc", BOTH, r"\\arc(?:sin|cos|tan|cot)|\\(?:sin|cos|tan) ?\^\{-1\}", None),
    ("scope-hyperbolic", BOTH, r"\\(?:sinh|cosh|tanh|coth)(?![A-Za-z])", None),
    ("scope-complex-exp", BOTH, r"(?<![A-Za-z])e\^\{(?:[^{}]|\{[^{}]*\})*?(?<![A-Za-z\\_])(?<!_\{)i(?![A-Za-z_])", None),
    ("scope-complex-exp", PHYS, r"(?<![A-Za-z])j\\omega|\\frac\{1\}\{[ij]\\omega|\+[ij]\\omega|\+\\frac\{1\}\{[ij]", None),
    ("scope-landau", MATH, r"(?<![A-Za-z\\}'])[oO]\((?:[xhnt](?:\^\{\d+\})?|1|\\frac\{1\}\{[nx](?:\^\{\d+\})?\})\)", None),
    ("scope-det", BOTH, r"\\begin\{vmatrix\}|\\det(?![A-Za-z])", None),
    ("scope-calculus", PHYS, r"\\frac\{d(?:\^\{2\})?[^{}]*\}\{d(?:[A-Za-z]|\\)|(?<![A-Za-z])d(?:\^\{2\})?[a-zA-Z]?/d[a-z]|\\d?dot(?:\{[A-Za-z\\]| ?[A-Za-z])|\\(?:i*int|oint)(?![A-Za-z])", None),
    ("scope-calculus", PHYS, r"nRT(?:_\{[^{}]*\})?\\log", "等温変化の仕事は，$p$-$V$ グラフの面積として比べるか，熱力学第一法則で熱量と結ぶ"),
    ("scope-transient", PHYS, r"e\^\{-(?=[^}]*t|(?:[^{}]|\{[^{}]*\})*t)(?:\\frac\{[^{}]*\}\{[^{}]*(?:R|C|L|\\tau)[^{}]*\}t?|t/\(?[^{}]*(?:R|C|L|\\tau)|\\frac\{[^{}]*R[^{}]*\}\{[^{}]*\}t|[^{}]*t[^{}]*/[^{}]*(?:R|C|L|\\tau))", None),
    ("scope-word", PHYS, r"e\^\{-\\lambda ?t\}", "半減期の式 $N=N_{0}\\Bigl(\\dfrac{1}{2}\\Bigr)^{\\frac{t}{T}}$ で書く"),
    ("scope-rotation", PHYS, r"\\frac\{1\}\{2\}I(?:_\{[^{}]*\})?\\omega ?(?:_\{[^{}]*\})?\^\{2\}|(?<![A-Za-z])I\\(?:alpha|beta|ddot)", None),
    ("congruence", MATH, r"\\equiv|\\pmod", None),
    ("iff", MATH, r"⇔", None),
]
# (id, 科目, 正規化した地の文の正規表現)。◇ は数式
METHOD_PROSE = [
    ("scope-lhopital", MATH,
     r"(?:分母と?[・,，も]?分子|分子と?[・,，も]?分母)(?:を|は|も|の)?(?:(?!約|割|掛|かけ|払|有理化|代入|展開|因数|。).){0,14}微分"
     r"|(?:分子|分母)を(?:◇で)?微分(?:(?!2乗|商の).){0,24}(?:分母|分子)(?:を|も)(?:◇で)?微分|上下を?(?:それぞれ|別々に)微分|不定形(?:(?!。).){0,20}微分"
     r"|(?:分子|分母)の(?:導関数|微分)(?:(?!。|2乗).){0,12}(?:分母|分子)の(?:導関数|微分)"),
    ("scope-taylor", BOTH, r"(?:[2-9二三]次|高次)の(?:項まで)?(?:の)?(?:近似|展開)|[2-9二三]次の項まで(?:展開|近似|とる|とっ)|無限級数で表"),
    ("scope-partial", BOTH, r"◇(?:と|,|，|および)◇の?(?:それぞれ(?:で|について|に関して)|(?:で|について|に関して)(?:それぞれ|別々に))微分|◇を定数とみて◇で微分(?:(?!。).)*◇を定数とみて◇で微分"),
    ("scope-arc", BOTH, r"逆(?:正弦|余弦|正接)"),
]

_QTY = {
    "加速度": "m/s^2", "速さ": "m/s", "速度": "m/s", "質量": "kg", "周期": "s", "振動数": "Hz", "波長": "m", "張力": "N",
    "垂直抗力": "N", "抗力": "N", "摩擦力": "N", "弾性力": "N", "重力": "N", "浮力": "N", "合力": "N", "向心力": "N", "運動量": "kg·m/s",
    "力積": "N·s", "仕事率": "W", "電力": "W", "仕事": "J", "エネルギー": "J", "熱量": "J", "圧力": "Pa", "体積": "m^3",
    "絶対温度": "K", "電流": "A", "電圧": "V", "電位差": "V", "電位": "V", "起電力": "V", "電気量": "C", "電荷": "C", "抵抗値": "Ω",
    "合成抵抗": "Ω", "電気容量": "F", "磁束密度": "T", "磁束": "Wb", "電場の強さ": "N/C", "ばね定数": "N/m", "力のモーメント": "N·m",
    "物質量": "mol", "高さ": "m", "距離": "m", "変位": "m", "振幅": "m", "時間": "s", "時刻": "s", "長さ": "m", "張力の大きさ": "N",
}
_RATIO_ASKED = re.compile(r"効率|屈折率|係数を|何倍|比を|比は|比の値|割合|倍率")
_QTY_RE = re.compile(r"(?<![一-龠])答?(?:初|重力|平均の?|最大の?|相対|静電|運動|位置|力学的|内部|消費|誘導|合成)?(" + "|".join(sorted(_QTY, key=len, reverse=True)) + r")(?:の大きさ|の強さ)?◇?(?:は|が|=|:|：)?$")
_NO_UNIT = re.compile(r"率|係数|比|効率|屈折|倍|番号|本数|個数|回数|質量数|指数|何番目|次数|割合|桁|枚|有効数字|反射の法則|sin|cos|tan")
_UNIT_AFTER = re.compile(
    r"^[\[(]?(?:[kmcnpμMGhT]?(?:mol|min|Hz|Pa|eV|Wb|rad|cal|Wh|[mgsAKNJWCVΩFHTLhtu])(?![A-Za-z])|℃|°|度|倍|回|個|本|番|秒|分|時間|メートル|センチ|キロ|ニュートン|ジュール|ワット|%|パーセント|桁|者|乗|次|つ|:|/|×|\+|-)")


def _check_methods(doc, subj):
    problem_math = "\n".join(norm_tex(b)[0] for _s, _e, _k, b in _math_segments(doc.problem)[0])
    problem_prose = norm_prose(doc.problem, _math_segments(doc.problem)[0])[0]
    seen = set()

    def add(rid, ln, ex, fix=None):
        if (rid, ln) not in seen:
            seen.add((rid, ln))
            doc.add(rid, ln, ex, fix=fix)

    for rid, subjects, pattern, fix in METHOD_MATH:
        if subj not in subjects or re.search(pattern, problem_math):
            continue
        for m in doc.math + doc.bare:
            for hit in re.finditer(pattern, m.s):
                add(rid, doc.line_of(m.at(hit.start())), m.raw[:60], fix)
    for rid, subjects, pattern in METHOD_PROSE:
        if subj not in subjects or re.search(pattern, problem_prose):
            continue
        for hit in re.finditer(pattern, doc.prose):
            if rid == "scope-lhopital" and not (r"\lim" in doc.all_math or "極限" in doc.prose or "不定形" in doc.prose):
                continue
            if not _refused(doc.prose, hit.end()):
                ln = doc.line_of(doc.prose_pos[hit.start()])
                add(rid, ln, doc.line_text(ln))
    _check_tuples(doc, add)
    for pattern, subjects, fix in SCOPE_WORDS:
        rx = word_re(pattern)
        if subj not in subjects or rx.search(problem_prose):
            continue
        for hit in rx.finditer(doc.prose):
            if _refused(doc.prose, hit.end()):
                continue
            ln = doc.line_of(doc.prose_pos[hit.start()])
            if (hit.group(), ln) in seen:
                continue
            seen.add((hit.group(), ln))
            doc.add("scope-word", ln, doc.line_text(ln), fix=fix, why="「{}」は高校の教科書の本文にない解法・用語の疑い".format(hit.group()))


def _refused(prose, end):
    """「ロピタルの定理は使わず」のように，使わないと言っているだけか。"""
    return bool(re.match(r"[^。，,]{0,12}(?:使わ(?:ず|ない)|用い(?:ず|ない)|によらず|を避け)", prose[end:end + 24]))


_P = r"(?:\(-?[0-9a-z_{}]+\)|-?\d+|[a-z]_\{\w+\})"
_PROD = re.compile(_P + r"[×·]?" + _P + r"-" + _P + r"[×·]?" + _P)


def _check_tuples(doc, add):
    """外積の成分計算と，点と平面の距離の公式。"""
    for m in doc.math:
        for i, c in enumerate(m.s):
            if c != "(":
                continue
            ev = Eval(m.s)
            ev.i = i
            try:
                body = ev.raw_group("(", ")")
            except Unknown:
                break
            parts = [p for _s, p, _o in _top_split(body, (",",))]
            if len(parts) == 3 and all(_PROD.fullmatch(p) and re.search(r"[×·_(]", p) for p in parts):
                add("scope-cross", doc.line_of(m.at(i)), m.raw[:60])
        for hit in re.finditer(r"\\frac\{\|", m.s):
            ev = Eval(m.s)
            ev.i = hit.start() + 5
            try:
                top, bottom = ev.raw_group(), ev.raw_group()
            except Unknown:
                continue
            if re.fullmatch(r"\\sqrt\{.*\}", bottom) and len(_top_split(bottom[6:-1], ("+",))) == 3 \
                    and bottom.count(r"\sqrt") == 1 \
                    and re.fullmatch(r"\|[^|]*\|", top) and r"\vec" not in top:
                add("scope-plane", doc.line_of(m.at(hit.start())), m.raw[:60])


_COURSE = {"Ⅰ": 1, "I": 1, "1": 1, "A": 1, "Ⅱ": 2, "II": 2, "2": 2, "B": 2, "Ⅲ": 3, "III": 3, "3": 3, "C": 3}


def course_of(problem, option=None):
    """問題文か --course が科目を示していれば，その集合。なければ空。"""
    text = option and "数学" + option or problem or ""
    found = set()
    for m in re.finditer(r"(?:数学|数)\s*((?:(?:Ⅰ|Ⅱ|Ⅲ|III|II|I|A|B|C|[123](?!\d|次|列|の))[・,，、+\s]{0,2})+)(?![A-Za-z])", text):
        found |= {{"I": "Ⅰ", "1": "Ⅰ", "II": "Ⅱ", "2": "Ⅱ", "III": "Ⅲ", "3": "Ⅲ"}.get(x, x)
                  for x in re.findall(r"III|II|I|[ⅠⅡⅢABC123]", m.group(1))}
    return found


# (使える科目, 数式, 地の文, 道具の名前)
COURSE_TOOLS = [
    ({"Ⅱ", "Ⅲ"}, r"(?<![A-Za-z])[fghy]'|\\frac\{d[^{}]*\}\{d[a-z]|\\int", r"微分(?:する|して|す|係数)|導関数|積分(?:する|して|す)", "微分・積分（数学Ⅱから）"),
    ({"Ⅱ", "Ⅲ"}, r"\\log", r"対数", "対数（数学Ⅱ）"),
    ({"B"}, r"\\sum", r"(?<![一-龠])漸化式", "Σ・漸化式（数学B）"),
    ({"B"}, r"E\(X\+Y\)|E\([A-Z](?:_\{\w+\})?\+", r"期待値の和|期待値の線形性", "期待値の和の公式（数学B）"),
    ({"C"}, r"\\vec", r"(?<![一-龠])ベクトル", "ベクトル（数学C）"),
    ({"Ⅲ"}, r"\\lim(?:(?!h→0).)*∞", r"合成関数の微分|積の微分|商の微分|部分積分|置換積分|はさみうち", "数学Ⅲの極限・微分・積分"),
]


def _check_course(doc, course):
    if not course:
        return
    if "Ⅲ" in course or course & {"Ⅱ"} and course & {"Ⅲ"}:
        course = course | {"Ⅱ", "B"}
    for allowed, math_pat, prose_pat, name in COURSE_TOOLS:
        if course & allowed or ("C" in course and "Ⅲ" in allowed and "Ⅱ" not in course) or re.search(prose_pat, doc.problem):
            continue
        if any(re.search(math_pat, norm_tex(b)[0]) for _s, _e, _k, b in _math_segments(doc.problem)[0]):
            continue
        hit = next((m for m in doc.math if re.search(math_pat, m.s)), None)
        pos = hit.start if hit else None
        if pos is None:
            p = re.search(prose_pat, doc.prose)
            pos = doc.prose_pos[p.start()] if p else None
        if pos is not None:
            ln = doc.line_of(pos)
            doc.add("scope-course", ln, doc.line_text(ln),
                    why="問題の科目（数学{}）より先の道具の疑い：{}".format("・".join(sorted(course)), name))


# ---------------------------------------------------------------------------------------------
# 論理の抜けの疑い（数学）
# ---------------------------------------------------------------------------------------------
def _check_logic(doc, subj):
    prose, mathtext = doc.prose, doc.all_math
    both = prose + doc.problem

    def at(m):
        return doc.line_of(doc.prose_pos[m.start()])

    for m in re.finditer(r"自明(?:である|であり|だ|に|な)|明らか(?:である|であり|だから|だ。|なので|。|に(?![なすしさせ]))", prose):
        if not re.search(r"(?:より|から|ので|ため)[,，]?$", prose[max(0, m.start() - 4):m.start()]):
            doc.add("obvious", at(m), doc.line_text(at(m)))
    if subj != "math":
        return
    known = mathtext + "\n" + "\n".join(norm_tex(b)[0] for _s, _e, _k, b in _math_segments(doc.problem)[0])
    solving = re.search(r"方程式|不等式|解け|を解く|解は", both)
    if solving and re.search(r"\\log ?_\{[^{}]*\}(?:\([^()]*[a-z]|[a-z|])", known) and "真数" not in prose and doc.math \
            and not re.search(r">0|0<|[a-z]>-?\d|\d<[a-z]", mathtext):
        m = next((x for x in doc.math if re.search(r"\\log ?_", x.s)), doc.math[0])
        doc.add("log-domain", doc.line_of(m.start), m.raw[:60])
    m = re.search(r"相加平均|相加[・,，と]?相乗|AM-GM", prose)
    if m and re.search(r"最小|最大", both) and "等号" not in prose:
        doc.add("am-gm-equality", at(m), doc.line_text(at(m)))
    m = re.search(r"両辺(?:を|は[^。]{0,16}?)?(?:それぞれ)?(?:2乗|平方)(?:して|する|すると|し|し,)", prose)
    if m and solving and re.search(r"\\sqrt\{[^{}]*[a-z]", known) and re.search(r"(?<![A-Za-z])x=|解", mathtext + prose) \
            and not re.search(r"代入|満た|確かめ|適さ|適する|不適|十分|同値|0以上|負でない|ともに正|証明", prose) and "⇔" not in mathtext \
            and not re.search(r"≧0|0≦", mathtext):
        doc.add("square-check", at(m), doc.line_text(at(m)))
    for m in re.finditer(r"両辺を◇(?:\([^()]*\))?で(?:割|除)", prose):
        start = doc.prose_pos[m.start() + 3]
        x = next((k.s.strip() for k in doc.math if k.start == start), "")
        names = free_vars(x) - {"e", "i"}
        if not names or re.fullmatch(r"-?(?:\d+|[a-z]|e)\^\{[^{}]*\}", x) and not re.match(r"-?[a-z]\^\{\d", x) and x[0] != "x":
            continue
        base = re.sub(r"^\(|\)$", "", re.sub(r"\^\{\d+\}$", "", x))
        parts = {base} | {n for n in names}
        shown = any(re.search(re.escape(p) + r"(?:≠0|>0|<0|≧1|>1)|0<" + re.escape(p) + r"|(?:≠|>)" + re.escape(p) + r"(?![A-Za-z])", known) for p in parts)
        window = prose[max(0, m.start() - 60):m.start()] + both
        if not shown and not re.search(r"◇(?:は|が)(?:正|負|0でない|0ではない|自然数)|正の(?:定数|実数|数)|自然数|0でない|≠0", window):
            doc.add("divide-zero", at(m), doc.line_text(at(m)))
    if re.search(r"必要十分条件|条件を求め|範囲を求め", doc.problem):
        for m in re.finditer(r"(?:であれば|ならば)(?:よい|十分)", prose):
            doc.add("sufficient", at(m), doc.line_text(at(m)))


def _check_gauss(doc, checker):
    if not checker.gauss:
        return
    for m, chain in checker.chains:
        s = m.s.replace(r"\lfloor", "[").replace(r"\rfloor", "]").replace("[ ", "[")
        for hit in re.finditer(r"\[([^\[\]]+)\+([^\[\]]+)\]=\[\1\]\+\[\2\]|\[(\d+)([a-z])\]=\3\[\4\]|\[([^\[\]]+)-([^\[\]]+)\]=\[\5\]-\[\6\]", s):
            if chain is next(c for k, c in checker.chains if k is m):
                doc.add("gauss-misuse", doc.line_of(m.start), hit.group())
        for (_r, A, _p, *_), (rel, B, _pos, *_q) in zip(chain, chain[1:]):
            A, B = (x.replace(r"\lfloor", "[").replace(r"\rfloor", "]").replace(" ", "") for x in (A, B))
            for left, r, right in ((A, rel, B), (B, {"<": ">", ">": "<", "≦": "≧", "≧": "≦"}.get(rel, rel), A)):
                inner = re.fullmatch(r"\[([^\[\]]*[a-z][^\[\]]*)\]", left)
                above = re.fullmatch(r"\[([^\[\]]*[a-z][^\[\]]*)\]\+1", left)
                if inner and ((right == inner.group(1) and r in "<>≧") or (right == inner.group(1) + "-1" and r in "≧<≦")) \
                        or above and right == above.group(1) and r in "≧<≦":
                    doc.add("gauss-misuse", doc.line_of(m.start), A + rel + B)
                    break


# ---------------------------------------------------------------------------------------------
# 物理：単位と有効数字
# ---------------------------------------------------------------------------------------------
def _answer_lines(doc):
    """答を書いた行。**答** の行とそれに続く行，行全体が太字の行。"""
    found, inside, empty = set(), False, False
    for i, l in enumerate(doc.lines, 1):
        if re.match(r"^\s*(?:-{3,}|#{1,6}\s)", l):
            inside = False
        if ANSWER_RE.match(l) or re.match(r"^\s*(?:\*\*)?\s*(?:答え?)\s*[:：　 ]", l):
            inside = True
            empty = not re.sub(r"^\s*\*\*[^*]*\*\*|答え?|[:：　 ]", "", l)     # 「**答**」だけの行なら，次の段落が答
        elif inside and (re.match(r"^\s*\*\*", l) or not l.strip() and not empty):
            inside = False
        elif l.strip():
            empty = False
        if inside or re.match(r"^\s*(?:[（(]\d+[)）]\s*)?\*\*(?!\s*解答)[^*]+\*\*[。\s]*$", l):
            found.add(i)
    return found


def _check_quantities(doc, checker):
    answers = _answer_lines(doc)
    measured = []
    ratio = bool(_RATIO_ASKED.search(doc.problem or doc.prose))     # 単位のない量も問われている
    if doc.problem and not re.search(r"\\mathrm|\\text|\d ?[a-zA-Zμ]|" + "|".join(_QTY), doc.problem):
        ratio = True      # 問題文に単位も物理量の名前もない（数の計算だけを問う）
    last = {}
    for m, chain in checker.chains:
        if m.kind != "bare":
            last.setdefault(id(m), (m, []))[1].append(chain)
    for m, cs in last.values():
        ln = doc.line_of(m.start)
        before, after = doc.prose_at(m.start, m.end, 24, 14)
        for k, chain in enumerate(cs):
            expr = chain[-1][1]
            lit = literal(expr)
            if not lit or chain[-1][0] in ("<", ">", "≦", "≧", "≠"):
                continue
            clause = re.split(r"[。,，;\n]", before)[-1]
            qty = _QTY_RE.search(clause)
            tail = after if k == len(cs) - 1 else ""
            unit = lit[4]
            if not unit and tail:
                u = re.match(r"^[\[(]?((?:[A-Za-zμΩ]+\d?(?:[·/](?=[A-Za-z(]))?)+)", tail)
                unit = re.sub(r"(?<=[A-Za-z])(\d)", r"^\1", u.group(1)) if u and _UNIT_AFTER.match(tail) else ""
            parsed = parse_unit(unit) if unit else None
            if qty and parsed and len(cs) == 1 and parsed[1] != parse_unit(_QTY[qty.group(1)])[1] and parsed[1] != _NODIM \
                    and qty.group(1) not in ("高さ", "長さ"):     # グラフの縦・横の長さは別の量を表す
                doc.add("unit-quantity", ln, "{}：{}".format(qty.group(1), unit))
            zero = not re.search(r"[1-9]", _LIT.match(expr).group())
            has_unit = bool(unit) or bool(_UNIT_AFTER.match(tail)) or r"\mathrm" in expr or r"\text" in expr
            named = re.search(r"(?:は|が|=|:|：)$", clause) and qty
            if not has_unit and not zero and "°" not in m.s and not _NO_UNIT.search(clause + tail[:6]) and "/" not in expr:
                if ln in answers and (lit[1] and not ratio or named) and not (len(cs) > 1 and r"\mathrm" in m.s) or (named and re.match(r"^(?:である|となる|。)", tail)):
                    if not (chain[0][1].startswith(("e", "n", "\\mu", "\\eta")) and len(chain) > 1):
                        doc.add("unit-missing", ln, (clause + _show(expr))[-50:])
            if ln in answers and lit[3] and (parsed or has_unit) and not zero:
                measured.append((lit[3], ln, _show(expr), lit[1]))
    for ln in sorted(answers):
        a = doc.starts[ln - 1]
        i, j = bisect_right(doc.prose_pos, a - 1), bisect_right(doc.prose_pos, a + len(doc.lines[ln - 1]) - 1)
        line = doc.prose[i:j]
        for hit in re.finditer(r"(?<![\d.◇A-Za-z(^])(\d+(?:\.\d+)?)(×10)?(?![\d.◇])", line):
            rest, clause = line[hit.end():] + "。", re.split(r"[。,，、;]", line[:hit.start()])[-1]
            num = hit.group(1)
            digits = len(num.replace(".", "").lstrip("0"))
            if hit.group(2) or not digits:
                continue
            unit = re.match(r"^[\[(]?[kmcnμMGh]?(?:mol|Hz|Pa|eV|Wb|[mgsAKNJWCVΩFHTL])(?![A-Za-z])", rest)
            if unit and not (("." not in num) and num.endswith("0")):
                measured.append((digits, ln, num + rest[:6], "." in num))
            elif "." in num and not ratio and not _UNIT_AFTER.match(rest) and not _NO_UNIT.search(clause + rest[:6]):
                doc.add("unit-missing", ln, line[:50])
    spec = {int(x) for x in re.findall(r"有効数字(?:は|を)?([1-9])(?:桁|けた|ケタ)", norm_prose(doc.problem, [])[0])}
    if not any(x[3] for x in measured):
        return
    if spec:
        for d, ln, ex, _dec in measured:
            if d not in spec:
                doc.add("sigfig", ln, ex, why="答の有効数字が {} 桁で，問題の指定（{} 桁）と違う".format(d, "・".join(map(str, sorted(spec)))))
    elif len({x[0] for x in measured}) > 1:
        doc.add("sigfig", measured[-1][1], "，".join("{}（{}桁）".format(x[2], x[0]) for x in measured[:4]))


# ---------------------------------------------------------------------------------------------
# 描画と書式（元のつづりを見る）
# ---------------------------------------------------------------------------------------------
def _in_math(doc, off):
    return any(s <= off < e for s, e, _k, _b in doc.segments)


def _check_spelling(doc, subj):
    seen = set()
    for rid, subjects, pattern, fix in SPELLING:
        if subj not in subjects:
            continue
        for m in re.finditer(pattern, doc.clean):
            ln = doc.line_of(m.start())
            if (rid, pattern, ln) in seen or (rid in ("cond-prob", "unknown-macro") and not _in_math(doc, m.start())):
                continue
            if rid == "unknown-macro" and re.search(r"\\(?:newcommand|def|DeclareMathOperator)\*?\s*\{?\s*" + re.escape(m.group(0)) + r"(?![A-Za-z])", doc.clean):
                continue
            seen.add((rid, pattern, ln))
            doc.add(rid, ln, m.group(0), fix=fix)


UNITS = (r"m/s\^?\{?2?\}?|m/s|km/h|kg|m|cm|mm|km|nm|s|N|J|W|V|A|mA|Hz|Pa|hPa|K|mol|C|F|μF|H|T|Wb|eV|MeV|rad|"
         r"N/m|J/K|J/\(mol\\cdot K\)|kWh|Ω|mL")


_SCRIPT = re.compile(r"([\^_])\s*(\{|\\[A-Za-z]+|\\.|[^\s{}])")


def _double_script(body):
    """x^{2}^{3} のように，上付き（下付き）の直後にもう1つ同じものが続く位置。"""
    for m in _SCRIPT.finditer(body):
        i = m.end()
        if body[m.start() - 1:m.start()] == "\\":
            continue
        if m.group(2) == "{":
            depth = 1
            while i < len(body) and depth:
                depth += {"{": 1, "}": -1}.get(body[i], 0) if body[i - 1] != "\\" else 0
                i += 1
        elif re.match(r"\\(?:frac|dfrac|tfrac|sqrt|mathrm|text|vec|bar)", m.group(2)):
            continue
        rest = body[i:].lstrip()
        if rest[:1] == m.group(1):
            yield m.start()


def _check_segments(doc, subj):
    seen = set()

    def add(rid, ln, ex):
        if (rid, ln) not in seen and subj in RULES[rid][1]:
            seen.add((rid, ln))
            doc.add(rid, ln, ex)

    for s, _e, kind, body in doc.segments:
        off, line_no = s + (1 if kind == "inline" else 2), doc.line_of(s)
        stack = []
        for m in re.finditer(r"\\(begin|end)\s*\{([A-Za-z]+\*?)\}", body):
            if m.group(1) == "begin":
                stack.append(m)
            elif stack and stack[-1].group(2) == m.group(2):
                stack.pop()
            else:
                add("env-pair", doc.line_of(off + m.start()), m.group())
        for m in stack:
            add("env-pair", doc.line_of(off + m.start()), m.group())
        depth, low = 0, 0
        for m in re.finditer(r"\\.|[{}]", body, re.S):
            depth += {"{": 1, "}": -1}.get(m.group(), 0)
            low = min(low, depth)
        if depth or low:
            add("brace-pair", line_no, body)
        for pos in _double_script(body):
            add("double-script", doc.line_of(off + pos), body[max(0, pos - 12):pos + 8])
        if subj == "math" and "aligned" in body:
            _check_aligned(doc, body, off)
        if kind in ("inline", "paren"):
            for m in re.finditer(r"\\[td]?frac(?![A-Za-z])", body):
                if m.group() == r"\frac" and "\\displaystyle" not in body and not _in_script(body, m.start()):
                    add("frac", doc.line_of(off + m.start()), body[m.start():m.start() + 30])
            m = re.search(r"\\(?:lim|sum|int)(?![A-Za-z])", body)
            if m and "\\displaystyle" not in body and not _in_script(body, m.start()):
                add("displaystyle", line_no, body)
        for m in re.finditer("[" + CIRCLED + "]", body):
            add("circled-in-math", doc.line_of(off + m.start()), body)
        if kind == "inline" and doc.line_text(line_no).lstrip().startswith("|") and re.search(r"(?<!\\)\|", body):
            add("table-pipe", line_no, body)
        for m in re.finditer(r"\\text\s*\{([^{}]*)\}", body):
            content, ln = m.group(1).strip(), doc.line_of(off + m.start())
            if re.fullmatch(r"[ァ-ヶ]{1,2}", content):
                add("text-blank", ln, m.group(0))
            elif re.fullmatch(r"(?:" + UNITS + r")(?:\^\{?-?\d\}?)?", content):
                add("text-unit", ln, m.group(0))
            elif len(content) >= 10 or re.search(r"[。，．]", content):
                add("text-long", ln, m.group(0))
        if subj == "physics":
            for m in re.finditer(r"(?<![\w{}.])\d+(?:\.\d+)?(?:\\[ ,;:!]|~|\s)+(?!\\)(" + UNITS + r")(?![A-Za-z_])", body):
                if len(re.sub(r"[^A-Za-z]", "", m.group(1))) > 1 or "." in m.group(0):
                    add("unit-italic", doc.line_of(off + m.start()), m.group(0))
            for m in _UNIT_NOSPACE.finditer(body):
                add("unit-nospace", doc.line_of(off + m.start()), m.group(0))
    if subj == "physics":
        for m in re.finditer(r"(?<![\w.])\d+(?:\.\d+)?(?:m/s²?|km/h|kg|cm|mm|km|nm|Hz|Pa|hPa|mol|eV|[NJWVAΩKT])(?![A-Za-z一-龠])", doc.math_mask):
            add("unit-nospace", doc.line_of(m.start()), m.group(0))
        if not re.search(r"コンデンサ(?!ー)", doc.problem):
            for m in re.finditer(r"コンデンサ(?!ー)", doc.math_mask):
                add("term-condenser", doc.line_of(m.start()), m.group(0))


_UNIT_NOSPACE = re.compile(r"(?:(?<![A-Za-z_{.\d])\d+(?:\.\d+)?|10\^\{-?\d+\}|10\^\d)(?=\\mathrm\s*\{\s*(?:" + UNITS + r")(?![A-Za-z]))")


# 制御語，エスケープした1文字，行送りを先に読む。例えば \& は整列点ではない。
_ALIGN_TOKEN = re.compile(
    r"\\(begin|end)\s*\{([A-Za-z]+\*?)\}|\\\\(?:\[[^\[\]\n]*\])?|\\[A-Za-z]+|\\.|%[^\n]*|[{}&=<>]"
)
_ALIGN_RELATIONS = {"=", "<", ">", r"\leqq", r"\geqq", r"\neq"}


def _check_aligned(doc, body, off):
    """aligned の直下だけで行と整列点を拾う。分数・添字・cases の中の記号は別の式。"""
    stack = []
    braces = 0
    for token in _ALIGN_TOKEN.finditer(body):
        value = token.group()
        if value == "{":
            braces += 1
        elif value == "}":
            braces = max(0, braces - 1)
        if braces:
            continue
        kind, name = token.groups()
        if kind == "begin":
            if not stack and name == "aligned":
                rows, start, markers, relations = [], token.end(), [], []
            stack.append((name, token.start()))
        elif kind == "end":
            if not stack or stack[-1][0] != name:
                continue     # 対応の誤りは env-pair が出す
            stack.pop()
            if not stack and name == "aligned":
                rows.append((start, token.start(), markers, relations))
                _check_aligned_rows(doc, body, off, rows)
        elif len(stack) == 1 and stack[0][0] == "aligned":
            if value.startswith(r"\\"):
                rows.append((start, token.start(), markers, relations))
                start, markers, relations = token.end(), [], []
            elif value == "&":
                markers.append(token.start())
            elif value in _ALIGN_RELATIONS:
                relations.append(token)


def _check_aligned_rows(doc, body, off, rows):
    """1組の関係式だけが対象。複数列，左寄せ，演算子からの継続行を誤ってそろえない。"""
    if any(len(markers) > 1 for _, _, markers, _ in rows):
        return
    anchored, misplaced = False, []
    for number, (start, end, markers, relations) in enumerate(rows, 1):
        if not relations:
            continue
        if markers:
            marker = markers[0]
            right = marker + 1
            while right < end and body[right].isspace():
                right += 1
            if any(op.start() == right for op in relations):
                anchored = True
                continue
            if len(relations) != 1 or relations[0].end() > marker or body[relations[0].end():marker].strip():
                continue
        if len(relations) == 1:
            misplaced.append((number, start, end, relations[0]))
    if anchored:
        _, _, why, _fix = RULES["aligned-anchor"]
        for number, start, end, op in misplaced:
            doc.add("aligned-anchor", doc.line_of(off + op.start()), body[start:end],
                    why="式の{}行目：{}（この行は &{}）".format(number, why, op.group()))
    elif len(misplaced) >= 2 and not any(markers for _, _, markers, _ in rows):
        _, start, end, op = misplaced[0]
        doc.add("aligned-guide", doc.line_of(off + op.start()), body[start:end])



def _check_lines(doc, subj, problem):
    lines = doc.lines
    nlines = len(lines)
    answer_lines = [i + 1 for i, l in enumerate(lines) if ANSWER_RE.match(l)]
    proof_lines = [i + 1 for i, l in enumerate(lines) if PROOF_END_RE.search(l)]
    # 答案の結び：最後の **答** の行。**答** が無ければ最後の（証明終）の行
    closing = answer_lines[-1] if answer_lines else (proof_lines[-1] if proof_lines else None)
    sep_after = None
    if closing:
        for i in range(closing, nlines):
            if re.match(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$", lines[i]):
                sep_after = i + 1
                break
    body_end = (sep_after - 1) if sep_after else nlines

    # **答**
    if not answer_lines:
        if not proof_lines or subj != "math":
            doc.add("answer-missing", 1, "")
        else:
            tail = [l.strip() for l in lines[:body_end] if l.strip()]
            # （証明終）で閉じた証明は **答** が無くてよい。（証明終）の後に本文が続くときだけ確かめさせる
            if not re.search(PROOF_END_RE.pattern + r"\s*$", tail[-1]):
                doc.add("answer-missing-proof", proof_lines[-1], lines[proof_lines[-1] - 1])
    for i, l in enumerate(lines[:body_end], 1):
        if re.search(r"\*\*\s*答\s*\*\*", l) and not ANSWER_RE.match(l) and i not in doc.display_lines:
            doc.add("answer-inline", i, l)
    if answer_lines:
        last = answer_lines[-1]
        bare = not ANSWER_RE.sub("", lines[last - 1]).strip()
        for i in range(last, body_end):
            l = lines[i].strip()
            if not l:
                continue
            if bare and "。" not in _prose(doc, i + 1) and not re.match(r"^[（(]?\s*(?:確認|検算|補足|注|※|参考)", l):
                continue  # 「**答**」だけの行の後に並べた答（場合分けの答など）
            if re.match(r"^[（(]?\s*(?:確認|検算|補足|注|※|参考)", l):
                doc.add("memo", i + 1, l)
            else:
                doc.add("after-answer", i + 1, l)
            break
    # 返答の末尾（最後の **答** の後の --- より後）は「検査：ERROR n 件・WARN n 件」の1行だけ
    if sep_after:
        for i in range(sep_after, nlines):
            l = lines[i].strip()
            if l and not CHECK_LINE_RE.match(l):
                doc.add("check-line", i + 1, l)
                break
    if not any(re.match(r"^\s*\*\*\s*解答\s*\*\*\s*$", l) for l in lines[:body_end]):
        doc.add("kaitou-missing", 1, "")

    # 行ごと
    eq_series = {}
    blocks, current = [], {"numbered": [], "displays": []}
    for i, l in enumerate(lines[:body_end], 1):
        if i in doc.display_lines and not l.lstrip().startswith("$$"):
            continue
        if re.match(r"^\s{0,3}(?:[-*+]|\d+\.)\s+\S", l) and not re.match(r"^\s*(?:-{3,}|\*{3,})\s*$", l):
            doc.add("bullet", i, l)
        if re.match(r"^\s*(?:#{1,6}\s*|\*\*|【|［|\[)?\s*" + SECTION_WORDS + r"\s*(?:\*\*|】|］|\])?\s*[:：]?\s*(?:\*\*)?\s*$", l) \
                or re.match(r"^\s*(?:\*\*|【)?" + SECTION_WORDS + r"(?:\*\*|】)?\s*[:：]", l):
            doc.add("sections", i, l)
        # 導出の区切り（小問・場合分けの見出し）：### …，**(1)**，(1)，［前半］，[1]，(i)
        if re.match(r"^\s*(?:#{1,6}\s|(?:\*\*)?\s*[（(]\d+[)）]|(?:\*\*)?\s*[\[［【][^\]］】]{1,8}[\]］】]|[（(](?:i|ii|iii|iv|v)[)）])", l):
            blocks.append(current)
            current = {"numbered": [], "displays": []}
        _check_eqno_line(doc, i, l, eq_series, current)
        if l.lstrip().startswith("$$"):
            # 1行の $$ 式（aligned・cases を含まない）
            seg = next((sg for sg in doc.segments if sg[2] == "display" and doc.line_of(sg[0]) == i), None)
            if seg and not re.search(r"\\begin\{(?:aligned|cases|array|gathered|split)\}", seg[3]):
                current["displays"].append(i)
        prose = _prose(doc, i)
        if re.search(r"(?:です|ます|ました|ません|でした|ましょう)(?:[。，、）)]|$)", prose):
            doc.add("desu-masu", i, l)
        for m in re.finditer(r"!\[([^\]]*)\]\(", l):
            alt = m.group(1)
            if re.search(r"[<$|\\]", alt):
                doc.add("alt-text", i, alt)
    blocks.append(current)
    for b in blocks:
        if b["numbered"] and b["displays"]:
            doc.add("eqno-display-mix", b["displays"][0], doc.line_text(b["displays"][0]))
    if len(eq_series) > 1:
        first = min(eq_series.values())
        doc.add("eqno-mixed", first, "系列: " + "，".join(sorted(eq_series)))
    touten = [i for i, l in enumerate(lines[:body_end], 1) if "、" in _prose(doc, i)]
    if touten:
        doc.add("touten", touten[0], "「、」が {} 行".format(len(touten)))
    _collapse(doc, "desu-masu")
    _collapse(doc, "bullet")
    if problem:
        if re.search("[" + CIRCLED + "]", problem) and "circled" in eq_series:
            doc.add("eqno-problem", eq_series["circled"], doc.line_text(eq_series["circled"]))
        if re.search(r"図\s*\d|下の図|右の図|左の図|上の図|図のように", problem):
            for i, l in enumerate(lines[:body_end], 1):
                if re.search(r"!\[図\s*\d", l) or re.search(r"(?<![解の])図\s*[0-9０-９]", _prose(doc, i)):
                    doc.add("fig-number", i, l)
                    break


def _prose(doc, ln):
    """行の地の文（数式とコードを除いたもの）。"""
    return doc.prose_lines[ln - 1] if 0 < ln <= len(doc.prose_lines) else ""


def _check_eqno_line(doc, i, l, series, block):
    prose = _prose(doc, i).rstrip()
    m = re.search(r"(?:……|…|\.\.\.|\s|　)(" + EQNO + r")\s*$", prose)
    if not m or "$" not in l:
        return
    if re.match(r"^\s*\*\*\s*答", l):
        return
    marker = m.group(1)
    if not re.search(r"\$\s*(?:\\quad|\\qquad|[ 　…\.])*\s*" + re.escape(marker) + r"\s*$", l) and "……" not in l:
        return
    if re.fullmatch(r"\(\d+\)", marker):
        doc.add("eqno-paren-digit", i, l)
        return
    kind = ("circled" if marker in CIRCLED else "roman" if re.fullmatch(r"\([ivx]+\)", marker)
            else "latin" if re.fullmatch(r"\([a-z]\)", marker) else "capital")
    series.setdefault(kind, i)
    block["numbered"].append(i)
    # 「　$式$　すなわち　$式$　……②」のように，式の間に短い語をはさむ形は正本の見本にあるので認める
    if not re.fullmatch(r"　\$[^$]+\$(?:[^$]*\$[^$]+\$)*　……" + re.escape(marker), l.rstrip()):
        doc.add("eqno-format", i, l)


def _check_prose(doc):
    for pat, rid in MEMO:
        for m in re.finditer(pat, doc.prose):
            ln = doc.line_of(doc.prose_pos[m.start()])
            if rid != "memo" or not re.search(r"逆に|同値|十分", doc.prose[max(0, m.start() - 40):m.start()]):
                doc.add(rid, ln, doc.line_text(ln))
            break


def lint_text(text, subject, problem=None, fmt="md", course=None):
    """答案を検査して findings を返す。"""
    doc = Doc(text, problem)
    if doc.code_wrapped:
        doc.add("code-wrap", 1, "```")
    for kind, pos in doc.delim_problems:
        if kind != "paren-delim" or fmt == "md":
            doc.add(kind, doc.line_of(pos), doc.line_text(doc.line_of(pos)))
    _check_spelling(doc, subject)
    _check_segments(doc, subject)
    if fmt == "md":
        _check_lines(doc, subject, problem)
        _check_prose(doc)
    checker = Checker(doc, subject)
    checker.arithmetic()
    checker.algebra()
    checker.roots()
    checker.taylor()
    if subject == "math":
        checker.derivative()
        checker.lhopital()
        _check_gauss(doc, checker)
        _check_course(doc, course_of(problem, course))
    else:
        _check_quantities(doc, checker)
    _check_methods(doc, subject)
    _check_logic(doc, subject)
    for rid in ("paren-delim", "desu-masu", "bullet", "iff", "congruence", "frac", "text-unit", "ineq", "scope-calculus"):
        _collapse(doc, rid)
    doc.findings.sort(key=lambda f: (LEVELS.index(f["level"]), f["line"], f["id"]))
    unique, seen = [], set()
    for f in doc.findings:
        key = (f["id"], f["line"], f["excerpt"], f["message"])
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique


def _collapse(doc, rid):
    """同じ直し方の指摘を1件にまとめる。"""
    hits = [f for f in doc.findings if f["id"] == rid]
    if len(hits) > 1:
        hits[0]["message"] += "（ほか {} か所）".format(len(hits) - 1)
        doc.findings = [f for f in doc.findings if f["id"] != rid or f is hits[0]]


# ---------------------------------------------------------------------------------------------
# --fix：書式のうち，意味を変えずに機械で直せるもの
# ---------------------------------------------------------------------------------------------
_FIX_TEX = [
    (r"\\(?:leqslant|leq|le)(?![A-Za-z])", r"\\leqq"), (r"\\(?:geqslant|geq|ge)(?![A-Za-z])", r"\\geqq"),
    (r"≤(?=[A-Za-z])", r"\\leqq "), (r"≤", r"\\leqq"), (r"≥(?=[A-Za-z])", r"\\geqq "), (r"≥", r"\\geqq"),
    (r"\\ln(?![A-Za-z])", r"\\log"), (r"\\phi(?![A-Za-z])", r"\\varphi"),
    (r"\\(?:implies|Longrightarrow)(?![A-Za-z])", r"\\Rightarrow"),
    (r"\\(?:approx|simeq)(?![A-Za-z])", r"\\fallingdotseq"), (r"≈(?=[A-Za-z])", r"\\fallingdotseq "), (r"≈", r"\\fallingdotseq"),
    (r"\\[dt]?binom\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"{}_{\1}\\mathrm{C}_{\2}"),
    (r"\\text\s*\{\s*((?:" + UNITS + r")(?:\^\{?-?\d\}?)?)\s*\}", r"\\mathrm{\1}"),
    (r"\\vec\s*\{\s*(\\?[A-Za-z]+)\s*(_(?:\{[^{}]*\}|[A-Za-z0-9]))\s*\}", r"\\vec{\1}\2"),
]


def fix_text(text, subject, problem=None, fmt="md"):
    """書式を直した本文と，直した件数。コードと問題文の引用には触れない。"""
    total = 0
    for _ in range(4):
        doc = Doc(text, problem)
        if doc.code_wrapped:
            return text, total
        edits = []
        for s, e, kind, body in doc.segments:
            new = body
            for pat, rep in _FIX_TEX:
                new = re.sub(pat, rep, new)
            new = _unbox(new)
            if subject == "physics":
                new = _UNIT_NOSPACE.sub(lambda m: m.group() + "\\ ", new)
            if kind in ("inline", "paren") and "\\displaystyle" not in new:
                new = re.sub(r"\\frac(?![A-Za-z])", lambda m: m.group() if _in_script(new, m.start()) else r"\dfrac", new)
                big = re.search(r"\\(?:lim|sum|int)(?![A-Za-z])", new)
                if big and not _in_script(new, big.start()):
                    new = "\\displaystyle" + ("" if new.startswith("\\") else " ") + new
            if fmt == "md" and kind in ("paren", "bracket"):
                mark = "$" if kind == "paren" else "$$"
                edits.append((s, e, mark + (new.strip() if kind == "paren" else new) + mark))
            elif new != body:
                width = 1 if kind == "inline" else 2
                edits.append((s + width, e - width, new))
        for m in re.finditer("、", doc.math_mask):
            edits.append((m.start(), m.end(), "，"))
        if subject == "physics" and not re.search(r"コンデンサ(?!ー)", doc.problem):
            edits += [(m.start(), m.end(), "コンデンサー") for m in re.finditer(r"コンデンサ(?!ー)", doc.math_mask)]
        if not edits:
            break
        total += len(edits)
        for s, e, new in sorted(edits, reverse=True):
            text = text[:s] + new + text[e:]
    return text, total


def _unbox(body):
    while True:
        m = re.search(r"\\f?boxed\s*\{", body)
        if not m:
            return body
        depth, j = 1, m.end()
        while j < len(body) and depth:
            if body[j] == "\\":
                j += 2
                continue
            depth += {"{": 1, "}": -1}.get(body[j], 0)
            j += 1
        if depth:
            return body
        body = body[:m.start()] + body[m.end():j - 1] + body[j:]



# ---------------------------------------------------------------------------------------------
# 図（svg-figures の lint_svg.py を呼ぶ）
# ---------------------------------------------------------------------------------------------
def svg_lint_path():
    here = os.path.dirname(os.path.abspath(__file__))
    cand = os.path.normpath(os.path.join(here, "..", "..", "svg-figures", "scripts", "lint_svg.py"))
    return cand if os.path.isfile(cand) else None


def check_figures(text, base_dir):
    """答案が参照する .svg を lint_svg.py にかける。戻り値は (findings, 実行したか, 説明)。"""
    paths = re.findall(r"!\[[^\]]*\]\(\s*<?([^)\s>]+\.svg)>?\s*\)", _mask_code(text))
    if not paths:
        return [], None, "図なし"
    tool = svg_lint_path()
    findings, ran = [], False
    for rel in dict.fromkeys(paths):
        full = rel if os.path.isabs(rel) else os.path.join(base_dir, rel)
        if not os.path.isfile(full):
            findings.append({"level": "WARN", "id": "svg-missing", "line": 0, "message": message(*RULES["svg-missing"][2:]),
                             "ref": None, "excerpt": rel})
            continue
        if tool is None:
            continue
        ran = True
        try:
            proc = subprocess.run([sys.executable, "-B", "-E", "-s", tool, "--display-width=650", full],
                                  capture_output=True, text=True, timeout=60)
            out = proc.stdout
        except (OSError, subprocess.SubprocessError) as exc:
            out = "{}: ERROR lint_svg.py を実行できない（{}）".format(full, exc)
        for line in out.splitlines():
            mm = re.match(r"^.*?: (ERROR|WARN)\s+(.*)$", line)
            if mm:
                findings.append({"level": mm.group(1), "id": "svg", "line": 0, "message": mm.group(2),
                                 "ref": (SV, "ERROR は直し，WARN は該当箇所を目で見て判断する。"), "excerpt": rel})
    if tool is None:
        return findings, False, "svg-figures の lint_svg.py が見つからないので，図の検査は実行していない"
    return findings, ran, "lint_svg.py を実行した" if ran else "図のファイルがないので lint_svg.py は実行していない"


# ---------------------------------------------------------------------------------------------
# 入出力・記録
# ---------------------------------------------------------------------------------------------
def read_input(path):
    if path == "-":
        data = sys.stdin.buffer.read()
    else:
        with open(path, "rb") as handle:
            data = handle.read()
    text = data.decode("utf-8-sig", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def text_hash(text):
    body = text.rstrip()
    body = body + "\n" if body else ""
    return hashlib.sha256(body.encode("utf-8", "surrogatepass")).hexdigest()


def state_dir(option=None):
    if option:
        return os.path.abspath(option)
    env = os.environ.get("HS_CHECK_STATE_DIR")
    if env and env.strip() and "${" not in env:
        return os.path.abspath(env)
    cwd = os.path.abspath(os.getcwd())
    cur = cwd
    while True:
        if os.path.exists(os.path.join(cur, ".git")):
            return os.path.join(cur, ".hs-check")
        parent = os.path.dirname(cur)
        if parent == cur:
            return os.path.join(cwd, ".hs-check")
        cur = parent


def load_state(folder):
    try:
        with open(os.path.join(folder, "state.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict) and isinstance(data.get("entries"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"version": 1, "entries": {}}


def save_state(folder, data):
    os.makedirs(folder, exist_ok=True)
    ignore = os.path.join(folder, ".gitignore")
    if not os.path.lexists(ignore):
        with open(ignore, "w", encoding="utf-8") as handle:
            handle.write("# hs_check.py の検査記録。git に入れない。\n*\n")
    tmp = os.path.join(folder, "state.json.tmp{}".format(os.getpid()))
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(folder, "state.json"))


def input_key(path):
    return "stdin" if path == "-" else os.path.realpath(path)


def counts(findings):
    """(ERROR, WARN, 書式) の件数。"""
    return tuple(sum(1 for f in findings if f["level"] == level) for level in LEVELS)


def tally_text(numbers):
    return "ERROR {} 件・WARN {} 件・書式 {} 件".format(*numbers)


def format_findings(findings, per_id=5):
    """1つの検査で出す行は per_id 件まで（件数の数え方は変えない）。"""
    out, shown, hidden = [], {}, {}
    for f in findings:
        key = (f["level"], f["id"])
        shown[key] = shown.get(key, 0) + 1
        if per_id and shown[key] > per_id:
            hidden[key] = hidden.get(key, 0) + 1
            continue
        where = "{}行".format(f["line"]) if f["line"] else "図"
        ref = f["ref"]
        refs = "（{}）".format(_short(ref[0])) if ref else ""
        ex = " ｜ " + f["excerpt"] if f["excerpt"] else ""
        out.append("{:<5} {:>4} [{}] {}{}{}".format(f["level"], where, f["id"], f["message"], refs, _one_line(ex, 70)))
    for (level, rid), n in hidden.items():
        out.append("{:<5}      [{}] 同じ検査の候補がほかに {} 件（同じ直し方で直す）".format(level, rid, n))
    return out


def _short(path):
    return path.replace("high-school-math-answers/", "math:").replace("high-school-physics-answers/", "physics:")


def _read_and_fix(args, path, problem):
    """答案を読む。--fix なら書式を直してファイルに書き戻す。"""
    if not args.fix:
        return read_input(path)
    if path == "-":
        print("--fix は答案のファイルに書き戻すので，標準入力では使えません。ファイルを指定してください。")
        return None
    text = read_input(path)
    new, n = fix_text(text, args.subject, problem, args.format)
    if new != text:
        tmp = path + ".tmp{}".format(os.getpid())
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write(new)
        os.replace(tmp, path)
    print("--fix：書式を {} か所直しました（{}）。".format(n, path))
    return new


def cmd_lint(args):
    problem = read_input(args.problem) if args.problem else None
    text = _read_and_fix(args, args.file, problem)
    if text is None:
        return 2
    findings = lint_text(text, args.subject, problem, args.format, args.course)
    e = counts(findings)[0]
    print("hs_check lint（{}）：{}。{}".format(args.subject, tally_text(counts(findings)), DISCLAIMER))
    for line in format_findings(findings):
        print(line)
    return 1 if e else 0


def cmd_run(args):
    problem = read_input(args.problem) if args.problem else None
    text = _read_and_fix(args, args.final, problem)
    if text is None:
        return 2
    findings = lint_text(text, args.subject, problem, args.format, args.course)
    base = os.getcwd() if args.final == "-" else os.path.dirname(os.path.abspath(args.final))
    if args.figdir:
        base = os.path.abspath(args.figdir)
    fig_findings, fig_ran, fig_note = check_figures(text, base)
    findings += fig_findings
    e, w, st = counts(findings)
    digest = text_hash(text)
    folder = state_dir(args.state_dir)
    state = load_state(folder)
    key = input_key(args.final)
    entry = state["entries"].get(key) or {"runs": []}
    pdigest = text_hash(problem) if problem is not None else None
    runs = entry["runs"]
    if args.new or (runs and runs[-1].get("problem_sha256") != pdigest) or (runs and runs[-1].get("subject") != args.subject):
        runs = []
    same = bool(runs) and runs[-1]["sha256"] == digest
    attempt = len([r for r in runs if not r.get("same")]) + (0 if same else 1)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    record = {"time": now, "sha256": digest, "subject": args.subject, "errors": e, "warns": w, "styles": st,
              "problem_sha256": pdigest, "figures": fig_note, "same": same, "attempt": attempt,
              "findings": [{k: f[k] for k in ("level", "id", "line", "message")} for f in findings],
              "tool": "hs_check.py " + __version__}
    runs.append(record)
    entry["runs"] = runs[-20:]
    state["entries"][key] = entry
    written = True
    try:
        save_state(folder, state)
    except OSError as exc:
        written = False
        fig_note += "。記録を書けなかった（{}）".format(exc)
    tally = tally_text((e, w, st))
    if not written:
        head = "検査を実行しましたが，記録を書けませんでした：{}。--state-dir に書ける場所を指定して run をやり直してください。".format(tally)
    elif same:
        head = "検査を実行しました（前回と同じ最終稿）：{}。本文を変えずに，提出の直前に verify を実行してください。".format(tally)
    elif attempt == 1 and (e or w or st):
        head = ("検査を実行しました（1回目）：{}。ERROR は直す。WARN は，示した箇所を答案と照らし，当たっているものを直す"
                "（範囲外の解法を実際に使っていたら，語を変えるのでなく解き方を書き換える）。書式は --fix で直せるものを直す。"
                "1回でまとめて直し，run をもう一度実行してください。").format(tally)
    elif attempt == 1:
        head = "検査を実行しました（1回目）：{}。本文を変えずに，提出の直前に verify を実行してください。".format(tally)
    elif attempt == 2:
        head = ("検査を実行しました（修正後の2回目）：{}。本文はもう変えず，提出の直前に verify を実行してください。"
                "WARN は文脈で判断して残してよい（返答の末尾の検査の行には件数だけを書く）。").format(tally)
    else:
        head = ("検査を実行しました（{}回目）：{}。修正は1回までの決まりを超えています（このコマンドは止めません）。"
                "本文はもう変えず，verify を実行してください。").format(attempt, tally)
    print(head)
    print(DISCLAIMER)
    print("図：" + fig_note)
    for line in format_findings(findings):
        print(line)
    if written:
        print("記録：{}（sha256:{}）".format(os.path.join(folder, "state.json"), digest[:12]))
    return 0 if written else 2


def cmd_verify(args):
    text = read_input(args.final)
    digest = text_hash(text)
    state = load_state(state_dir(args.state_dir))
    key = input_key(args.final)
    entry = state["entries"].get(key)
    latest = entry["runs"][-1] if entry and entry.get("runs") else None
    if latest is None or latest["sha256"] != digest:
        # 別の入力（ファイルで run し，標準入力で verify したときなど）の最後の記録と合うか
        others = [(e["runs"][-1], k) for k, e in state["entries"].items() if e.get("runs") and k != key]
        others = [o for o in others if o[0]["sha256"] == digest]
        if latest is None and others:
            latest = max(others, key=lambda o: o[0]["time"])[0]
        elif latest is None:
            print("照合できません：この最終稿を検査した run の記録がありません。run を実行してから verify してください。")
            return 1
        else:
            print("最終稿が最後の run の記録と違います（記録 sha256:{}，今 sha256:{}）。本文を変えたなら run をやり直し，"
                  "そのあと本文を変えずに verify してください。".format(latest["sha256"][:12], digest[:12]))
            return 1
    rest = "ERROR {} 件・WARN {} 件".format(latest["errors"], latest["warns"])
    print("照合しました：最終稿のハッシュが最後の run の記録と合いました（{}，{}回目の run，{}）。".format(
        rest, latest.get("attempt", "?"), latest["time"]))
    print("この照合は検査を実行した本文と同じであることを示すだけで，答案の正しさの合格を示すものではありません。")
    if latest["errors"]:
        print("ERROR が残った記録です。直して run からやり直すか，直せない理由を本文の外で利用者に伝えてください（末尾の検査の行には件数だけを書く）。")
    return 0


RULES_HEAD = """# 検査の規則一覧（{subject}）

`scripts/hs_check.py rules --subject {subject}` の出力をそのまま置いたもの。手で直さない（規則を変えたら hs_check.py を直して作り直す）。
Python が使えず検査を実行できないときは，この一覧で答案を目で点検する（検査を実行したことにはならない）。
各行は「なぜか → 何に直すか・何と照らすか」。ERROR は機械で確実に言える誤り，WARN は文脈で決まるので自分で確かめるもの，
書式は読みやすさとそろえ方で，数学・物理の誤りではない。用語と範囲の出典は `term-sources.md`（数学のスキルの references）。
"""

# --fix で直す規則
FIXABLE = ("ineq", "ln", "phi", "implies", "approx", "binom", "boxed", "frac", "displaystyle", "paren-delim", "touten", "text-unit",
           "unit-nospace", "vec-subscript", "term-condenser")


# 検査が見つけられない誤り。規則の一覧の最後に出し，SKILL.md の「出力前の点検」で答案を書いた本人が確かめる
LIMITS = [
    (BOTH, "**立式の誤り。** 問題の読み違い，条件の取り落とし，数値の写し間違い，法則や公式の選び違い。その後の計算が合っていれば何も出ない"),
    (BOTH, "**問いとの食い違い。** 求めるものが違う，答が全部そろっていない，小問どうしや図と本文が合わない"),
    (BOTH, "**文字が要る計算。** 前に定めた関数や文字の値を代入した等式（$f(2)=5$，$v^{2}=2gh$ に数を入れた式など），1行目の文字式（定義か計算か区別できない）"),
    (MATH, "**読めない計算。** 複素数の計算，ベクトルや点の成分の組，集合と要素の個数，帯分数，途中を「…」で省いた式。値が求まらないときは何も出さない"),
    (MATH, "**論理の中身。** 場合分けの漏れ，必要条件と十分条件の取り違え，証明の循環。検査が見るのは「真数」「等号」「逆に」などの語や式の有無だけ"),
    (MATH, "**結果だけを書いた範囲外の解法。** ロピタルの定理やテイラー展開で求めた値だけを，途中を書かずに示したもの"),
    (PHYS, "**力や向きの誤り。** はたらく力の数え落とし，符号と正の向きの食い違い，慣性力の入れ忘れ"),
    (PHYS, "**文字式の次元。** 単位を見るのは数値の式と答だけ。℃ と K の換算も見ない"),
    (PHYS, "**有効数字の一部。** 末尾が 0 の整数（20 など）の桁数，途中で丸めすぎたこと"),
    (BOTH, "**検算の許容。** 丸めた値どうしの計算は末位の違いを許すので，それより小さい誤りは出ない"),
]


def rules_markdown(subject):
    """検査の規則一覧（Markdown）。"""
    out = [RULES_HEAD.format(subject=subject).rstrip(), ""]

    def esc(x):
        return x.replace("|", "\\|")

    for level, title in (("ERROR", "ERROR：確実に直す"), ("WARN", "WARN：自分で確かめる"), (STYLE, "書式：そろえる")):
        out += ["## " + title, "", "| 検査 | なぜか → 何に直すか・何と照らすか |", "|---|---|"]
        for rid, (lv, subjects, why, fix) in RULES.items():
            if lv == level and subject in subjects and rid != "scope-word":
                out.append("| {}{} | {} |".format(rid, "（--fix）" if rid in FIXABLE else "", esc(message(why, fix))))
        out.append("")
    out += ["## 記号ごとの直し方（書式の symbol）", "", "| 書いたもの（正規表現） | 何に直すか |", "|---|---|"]
    for rid, subjects, pattern, fix in SPELLING:
        if subject in subjects and fix:
            out.append("| `{}` | {} |".format(esc(pattern), esc(fix)))
    out += ["", "## 範囲外の解法の疑い（WARN の scope-word。問題文にある語は出さない）", "",
            "| 語（正規表現） | 代わりの書き方・照らすもの |", "|---|---|"]
    for pattern, subjects, fix in SCOPE_WORDS:
        if subject in subjects:
            out.append("| `{}` | {} |".format(esc(pattern), esc(fix)))
    out += ["", "## 検査が見つけられない誤り", "", "書いた本人が，SKILL.md の「出力前の点検」で確かめる。", ""]
    out += ["- " + text for subjects, text in LIMITS if subject in subjects]
    return "\n".join(out) + "\n"


def cmd_rules(args):
    sys.stdout.write(rules_markdown(args.subject))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="hs_check.py", description="高校数学・物理の答案の機械検査と記録。" + DISCLAIMER)
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")

    def common(p):
        p.add_argument("--subject", choices=("math", "physics"), required=True, help="科目")
        p.add_argument("--problem", help="問題文のファイル（問題文の用語・番号・図との照合に使う）")
        p.add_argument("--fix", action="store_true", help="書式のうち機械的に直せるものを，答案のファイルに書き戻してから検査する")
        p.add_argument("--course", help="問題の科目（Ⅰ，A，Ⅱ，B，Ⅲ，C。ⅠA のように並べてよい）。問題文に書いてあれば要らない")
        p.add_argument("--format", choices=("md", "other"), default="md",
                       help="md（既定。Markdown＋$）/ other（呼び出し側が別の形式を指定したとき。Markdown の検査を省く）")

    p_lint = sub.add_parser("lint", help="答案を検査する（記録しない）")
    common(p_lint)
    p_lint.add_argument("file", help="答案の Markdown（- で標準入力）")
    p_run = sub.add_parser("run", help="lint をまとめて実行し，最終稿のハッシュと結果を記録する")
    common(p_run)
    p_run.add_argument("--final", required=True, help="最終稿（- で標準入力）")
    p_run.add_argument("--figdir", help="図のファイルを探すフォルダ（既定は最終稿のフォルダ，標準入力なら作業ディレクトリ）")
    p_run.add_argument("--state-dir", help="記録のフォルダ（既定は git の最上位か作業ディレクトリの .hs-check/）")
    p_run.add_argument("--new", action="store_true", help="同じファイルで別の答案を書き始めたとき，回数を数え直す")
    p_verify = sub.add_parser("verify", help="最終稿が最後の run の記録と同じかを照らす（読むだけ）")
    p_verify.add_argument("--final", required=True, help="提出する最終稿（- で標準入力）")
    p_verify.add_argument("--state-dir", help="記録のフォルダ")
    p_rules = sub.add_parser("rules", help="規則の一覧を Markdown で出す（references/check-rules.md の元）")
    p_rules.add_argument("--subject", choices=("math", "physics"), required=True, help="科目")
    args = parser.parse_args(argv)
    if args.command == "rules":
        return cmd_rules(args)
    if args.command == "lint":
        return cmd_lint(args)
    if args.command == "run":
        return cmd_run(args)
    if args.command == "verify":
        return cmd_verify(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
