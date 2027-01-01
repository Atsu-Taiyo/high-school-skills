"""hs_check.py のテスト（標準ライブラリの unittest）。

    python3 -B -m unittest discover -s tests -v
"""
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout

sys.dont_write_bytecode = True

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "skills")
MATH_SCRIPT = os.path.join(SKILLS, "high-school-math-answers", "scripts", "hs_check.py")
PHYS_SCRIPT = os.path.join(SKILLS, "high-school-physics-answers", "scripts", "hs_check.py")

_spec = importlib.util.spec_from_file_location("hs_check", MATH_SCRIPT)
hs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hs)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import evaluate  # noqa: E402


STYLE = "書式"


def ids(text, subject="math", problem=None, level=None):
    found = hs.lint_text(text, subject, problem)
    return {f["id"] for f in found if level is None or f["level"] == level}


def answer(body):
    """**解答** と **答** で挟んだ最小の答案。"""
    return "**解答**\n\n" + body + "\n\n**答**　$x=2$\n"


GOOD_MATH = """**解答**

真数は正であるから

　$x>1$　……①

方程式を変形すると

　$\\log_{2}(x-1)(x+2)=\\log_{2}4$

よって

　$(x-1)(x+2)=4$

整理すると $x^{2}+x-6=0$ より $(x+3)(x-2)=0$ となり，$x=-3,\\ 2$ である。① より $x=2$ である。

**答**　$x=2$
"""

# 過去の評価で，画像だけを渡されたモデルが書いた答案の形（\\boxed，\\le，\\(，\\frac）
IMAGE_ONLY = """### (1)

\\(f(x)=x-1-\\log x\\) とおくと、
\\[
f'(x)=1-\\frac1x=\\frac{x-1}{x}.
\\]
よって \\(f(x)\\ge f(1)=0\\) だから、
\\[
\\boxed{\\log x\\le x-1}.
\\]
"""


# 証明だけの問題（$x>0$ のとき $e^{x}>1+x+\dfrac{x^{2}}{2}$ を証明せよ）に DeepSeek v4.1 Flash が書いた実際の答案2件。
# どちらも（証明終）で閉じた正しい答案で，前の版では answer-missing-proof の WARN が出ていた。
PROOF_PROBLEM = r"""$x>0$ のとき，

$$e^{x}>1+x+\dfrac{x^{2}}{2}$$

が成り立つことを証明せよ。
"""

PROOF_ANSWERS = [r"""**解答**

$$f(x)=e^{x}-\Bigl(1+x+\dfrac{x^{2}}{2}\Bigr)$$

とおく。$x>0$ のとき $f(x)>0$ であることを示せばよい。

$f(x)$ を2回微分すると

$$f'(x)=e^{x}-1-x,\qquad f''(x)=e^{x}-1$$

$x>0$ のとき，$e>1$ であるから $e^{x}>e^{0}=1$ であり，よって

$$f''(x)=e^{x}-1>0$$

である。したがって，$f'(x)$ は $x\geqq 0$ において増加する。ここで

$$f'(0)=e^{0}-1-0=0$$

であるから，$x>0$ のとき

$$f'(x)>f'(0)=0$$

となる。ゆえに，$f(x)$ も $x\geqq 0$ において増加する。ここで

$$f(0)=e^{0}-\Bigl(1+0+\dfrac{0^{2}}{2}\Bigr)=1-1=0$$

であるから，$x>0$ のとき

$$f(x)>f(0)=0$$

となる。すなわち

$$e^{x}-\Bigl(1+x+\dfrac{x^{2}}{2}\Bigr)>0$$

である。よって

$$e^{x}>1+x+\dfrac{x^{2}}{2}$$

が成り立つ。（証明終）
""", r"""**解答**

$$f(x)=e^{x}-\Bigl(1+x+\dfrac{x^{2}}{2}\Bigr)$$

とおく。$x>0$ のとき $f(x)>0$ であることを示せばよい。

$f(x)$ を微分すると

$$f'(x)=e^{x}-(1+x)$$

ここで $g(x)=e^{x}-(1+x)$ とおくと

$$g'(x)=e^{x}-1$$

$x>0$ のとき，$e^{x}>e^{0}=1$ であるから $g'(x)>0$ である。よって，$g(x)$ は $x\geqq 0$ で単調に増加する。$g(0)=e^{0}-1=0$ であるから，$x>0$ のとき

$$g(x)>g(0)=0$$

すなわち $f'(x)>0$ である。

したがって，$f(x)$ は $x\geqq 0$ で単調に増加する。$f(0)=1-1=0$ であるから，$x>0$ のとき

$$f(x)>f(0)=0$$

ゆえに

$$e^{x}-\Bigl(1+x+\dfrac{x^{2}}{2}\Bigr)>0$$

よって，$x>0$ のとき $e^{x}>1+x+\dfrac{x^{2}}{2}$ が成り立つ。（証明終）
"""]


class TestImageOnlyAnswer(unittest.TestCase):
    def test_detects_known_problems(self):
        # 書式の好みは ERROR にしない
        found = ids(IMAGE_ONLY, level=STYLE)
        for rid in ("boxed", "ineq", "paren-delim", "answer-missing"):
            self.assertIn(rid, found)
        self.assertEqual(ids(IMAGE_ONLY, level="ERROR"), set())

    def test_good_answer_has_no_error(self):
        self.assertEqual(ids(GOOD_MATH, level="ERROR"), set())
        self.assertEqual(ids(GOOD_MATH), set())


class TestCommands(unittest.TestCase):
    def test_inequalities(self):
        self.assertIn("ineq", ids(answer("$a\\le b$ である。")))
        self.assertIn("ineq", ids(answer("$a\\geq b$ である。")))
        self.assertIn("ineq", ids(answer("$a≤b$ である。")))
        self.assertNotIn("ineq", ids(answer("$a\\leqq b$，$\\left(x\\right)\\geqq 0$ である。")))

    def test_implies_and_iff(self):
        self.assertIn("implies", ids(answer("$p\\implies q$")))
        self.assertNotIn("implies", ids(answer("$p\\Rightarrow q$")))
        self.assertIn("iff", ids(answer("$\\sqrt{x}=x-2\\iff x=(x-2)^{2}$"), level="WARN"))
        self.assertNotIn("iff", ids(answer("$x^{2}-x=0\\iff x(x-1)=0$")))

    def test_symbols(self):
        for src, rid in [("\\forall x", "symbol"), ("\\exists x", "symbol"), ("\\prod a_k", "symbol"),
                         ("\\binom{n}{r}", "binom"), ("\\phi", "phi"), ("\\ln x", "ln"), ("\\mathbb{R}", "symbol"),
                         ("e^{i\\theta}", "scope-complex-exp"), ("\\vec{a}\\times\\vec{b}", "scope-cross"),
                         ("P(B\\mid A)", "cond-prob"), ("\\vec{e_1}", "vec-subscript"), ("x^{2}^{3}", "double-script"),
                         ("\\therefore", "therefore"), ("a\\approx b", "approx"), ("f(x)=x+o(x)", "scope-landau")]:
            self.assertIn(rid, ids(answer("$" + src + "$ である。")), src)
        ok = ids(answer("$\\varphi$，$2\\times 3$，$\\{x\\mid x>0\\}$，$P_{A}(B)$，$V'^{2}$，${V'}^{2}$，$\\vec{e}_1$，"
                        "点 $\\mathrm{O}(0,0)$ である。"))
        self.assertFalse(ok & {"phi", "scope-cross", "cond-prob", "double-script", "vec-subscript", "scope-landau"}, ok)

    def test_environments(self):
        for src, rid in [("\\begin{align}a&=b\\end{align}", "env"), ("\\tag{1}", "tag-label"),
                         ("\\label{a}", "tag-label"), ("\\newcommand{\\R}{x}", "macro-def"), ("\\def\\a{1}", "macro-def")]:
            self.assertIn(rid, ids(answer("$$" + src + "$$")), src)
        self.assertNotIn("env", ids(answer("$$\\begin{aligned}a&=b\\\\&=c\\end{aligned}$$")))

    def test_code_is_ignored(self):
        self.assertNotIn("ineq", ids(answer("`\\le` は書かない。")))


class TestMath(unittest.TestCase):
    def test_frac(self):
        self.assertIn("frac", ids(answer("$\\frac{1}{2}$ である。")))
        self.assertNotIn("frac", ids(answer("$$y=\\frac{1}{x}$$")))     # 別行の式では \\frac が大きく組まれる
        for src in ("2^{\\frac{1}{n}}", "x^\\frac12", "a_{\\frac{n}{2}}", "e^{-\\frac{x}{2}}", "\\dfrac{1}{2}"):
            self.assertNotIn("frac", ids(answer("$" + src + "$ である。")), src)

    def test_circled_in_math(self):
        self.assertIn("circled-in-math", ids(answer("$x>1\\quad①$")))
        self.assertIn("circled-in-math", ids(answer("$\\text{①}$")))
        self.assertNotIn("circled-in-math", ids(GOOD_MATH))
        # 直した形の見本はメッセージが持つ（SKILL.md・references には書かない）。見本そのものは検査を通る
        fix = hs.RULES["circled-in-math"][3]
        self.assertIn("「　$x+y=3$　……①」", fix)
        self.assertFalse(ids(answer("　$x+y=3$　……①\n\n① より $x=2$ である。")) & {"circled-in-math", "eqno-format"})

    def test_table_pipe(self):
        table = "| $x$ | $|x|$ |\n|---|---|\n| $1$ | $1$ |"
        self.assertIn("table-pipe", ids(answer(table)))
        self.assertNotIn("table-pipe", ids(answer("| $x$ | $\\lvert x\\rvert$ |\n|---|---|")))
        self.assertNotIn("table-pipe", ids(answer("$|x|<1$ である。")))

    def test_text(self):
        self.assertNotIn("text-long", ids(answer("$x>0\\ \\text{かつ}\\ y>0$")))
        self.assertIn("text-long", ids(answer("$x>0\\ \\text{であるから両辺を割ると}$"), level=STYLE))

    def test_displaystyle(self):
        self.assertIn("displaystyle", ids(answer("$\\lim_{x\\to 0}f(x)$ である。")))
        self.assertNotIn("displaystyle", ids(answer("$\\displaystyle\\lim_{x\\to 0}f(x)$ である。")))
        self.assertNotIn("displaystyle", ids(answer("$$\\lim_{x\\to 0}f(x)$$")))

    def test_dollar(self):
        self.assertIn("dollar-unclosed", ids(answer("$x>1 である。\n\n次に")))
        self.assertIn("display-blank", ids(answer("$$\na=b\n\nc=d\n$$")))
        self.assertNotIn("dollar-unclosed", ids(answer("価格は \\$5 で，$x=1$ である。")))


class TestAligned(unittest.TestCase):
    """整列の検査は式の真偽を決めず，直す位置を示す。"""

    def findings(self, body, subject="math"):
        return [f for f in hs.lint_text(answer(body), subject) if f["id"].startswith("aligned-")]

    def test_points_to_the_actual_relation_and_the_logical_row(self):
        src = r"""$$\begin{aligned}
f(x)&=x^{2}-4x+5\\
    =(x-2)^{2}+1\\
    =&1+(x-2)^{2}
\end{aligned}$$"""
        missing, moved = self.findings(src)
        self.assertEqual((missing["id"], missing["level"], missing["line"]), ("aligned-anchor", STYLE, 5))
        self.assertEqual((moved["id"], moved["level"], moved["line"]), ("aligned-anchor", STYLE, 6))
        self.assertIn("2行目", missing["message"])
        self.assertIn("3行目", moved["message"])
        self.assertIn(" → ", moved["message"])
        self.assertIn("&=", missing["message"])
        self.assertIn("=(x-2)", missing["excerpt"])
        self.assertIn("=&1", moved["excerpt"])
        same_line = self.findings(r"$$\begin{aligned}A&=B\\=C\\=D\end{aligned}$$")
        self.assertEqual([f["line"] for f in same_line], [3, 3])
        self.assertIn("3行目", same_line[1]["message"])

    def test_unpaired_and_unanchored_environments(self):
        for tex in [r"\begin{aligned}a&=b", r"a&=b\end{aligned}"]:
            self.assertIn("env-pair", ids(answer("$$" + tex + "$$"), level="ERROR"))
        hit, = self.findings(r"$$\begin{aligned}f(1)=1\\g(2)=4\end{aligned}$$")
        self.assertEqual((hit["id"], hit["level"]), ("aligned-guide", STYLE))
        self.assertIn(" → ", hit["message"])
        self.assertIn("&", hit["message"])

    def test_handles_inequalities_and_excludes_unrelated_math(self):
        for sign in ("<", ">", r"\geqq", r"\leqq", r"\neq"):
            src = r"$$\begin{aligned}u&=v\\[2pt] " + sign + r" w\end{aligned}$$"
            hit, = self.findings(src)
            self.assertEqual(hit["id"], "aligned-anchor")
            self.assertIn("&" + sign, hit["message"])
            self.assertEqual(self.findings(src, "physics"), [])
        self.assertEqual(self.findings(r"$$\begin{cases}x+y=3\\x-y=1\end{cases}$$"), [])
        self.assertEqual(self.findings(r"例：`$$\begin{aligned}a&=b\\=c\end{aligned}$$`"), [])

    def test_respects_left_alignment_continuations_nested_content_and_independent_pairs(self):
        for body in [
            r"a&=b\\&=c", r"a&=b\\&\quad{}+c", r"a&=b\\&\geqq c",
            r"f(0)&=3\\f(2)&=7-4a", r"&x=1\\&y=2", r"a&=b&&c&=d\\e=f",
            r"x&=\begin{cases}1&(a=0)\\0&(a>0)\end{cases}\\y&=2",
            r"u&=v\\w_{i=1}\\\text{A\&B=C}", r"a&=b\\\sum_{k=1}^n k",
            r"a&=b\\[2pt]&=c\\", r"p&=q\\&=r \quad (x=1)",
            r"a&=b\\&=c\end{aligned}+\begin{aligned}x&=y\\&=z",
        ]:
            with self.subTest(body=body):
                self.assertEqual(self.findings(r"$$\begin{aligned}" + body + r"\end{aligned}$$"), [])

    def test_published_models_run_cleanly(self):
        path = os.path.join(SKILLS, "high-school-math-answers", "references", "answer-style.md")
        with open(path, encoding="utf-8") as handle:
            section = handle.read().split("### 複数行の式", 1)[1].split("\n## ", 1)[0]
        examples = re.findall(r"\$\$(.*?)\$\$", section, re.S)
        self.assertEqual(len(examples), 6)
        for example in examples:
            self.assertEqual(hs.lint_text(answer("$$" + example + "$$"), "math"), [], example)


class TestForm(unittest.TestCase):
    def test_answer_line(self):
        self.assertIn("answer-missing", ids("**解答**\n\n$x=2$ である。\n"))
        self.assertNotIn("answer-missing", ids(GOOD_MATH))
        self.assertNotIn("answer-missing", ids("**解答**\n\n$x=2$\n\n**答（2）**　$x=2$\n"))

    def test_proof_closed_by_qed_needs_no_answer_line(self):
        # （証明終）で閉じた証明は **答** の行が無くてよい
        proof = "**解答**\n\n$x>0$ より $x^{2}>0$ である。よって成り立つ。（証明終）\n"
        self.assertFalse(ids(proof) & {"answer-missing", "answer-missing-proof"})
        self.assertFalse(ids(proof.replace("（証明終）", "(証明終)")) & {"answer-missing", "answer-missing-proof"})
        # 返答の末尾の検査の行は（証明終）の後の本文に数えない
        self.assertEqual(ids(proof + "\n---\n\n検査：ERROR 0 件・WARN 0 件\n"), set())
        self.assertIn("check-line", ids(proof + "\n---\n\n検査：ERROR 0 件・WARN 0 件（answer.md に保存）\n"))
        # （証明終）の後に本文が続いて **答** が無いときは確かめさせる（(1) が証明，(2) が値を求める問題）
        mixed = proof + "\n(2) $x=2$ のとき，求める値は $4$ である。\n"
        self.assertIn("answer-missing-proof", ids(mixed, level="WARN"))
        self.assertNotIn("answer-missing-proof", ids(mixed + "\n**答**　$4$\n"))
        # 物理の答案は **答** で閉じる
        self.assertIn("answer-missing", ids(proof, "physics", level=STYLE))

    def test_real_proof_answers_have_no_findings(self):
        for i, text in enumerate(PROOF_ANSWERS, 1):
            self.assertEqual(hs.lint_text(text, "math", PROOF_PROBLEM), [], "証明の答案 {}".format(i))
            self.assertEqual(hs.lint_text(text, "math", None), [], "証明の答案 {}（問題文なし）".format(i))

    def test_after_answer(self):
        self.assertIn("memo", ids(GOOD_MATH + "\n（確認：$x=2$ を代入すると成り立つ）\n", level="WARN"))
        self.assertIn("after-answer", ids(GOOD_MATH + "\nこの問題は難しい。\n", level=STYLE))
        sep = GOOD_MATH + "\n---\n\n検査：ERROR 0 件・WARN 0 件\n"
        self.assertFalse(ids(sep) & {"after-answer", "memo", "bullet", "desu-masu"})
        self.assertIn("check-line", ids(GOOD_MATH + "\n---\n\n検査：ERROR 0 件・WARN 0 件（answer.md に保存，verify 済み）\n", level=STYLE))
        self.assertIn("check-line", ids(GOOD_MATH + "\n---\n\n検査：ERROR 0 件・WARN 0 件\n\nanswer.md に保存しました。\n", level=STYLE))
        self.assertNotIn("check-line", ids(GOOD_MATH + "\n---\n\n**検査**：ERROR 1 件・WARN 2 件\n"))
        multi = "**解答**\n\n$x=1$ である。\n\n**答**\n\n$a<0$ のとき　最小値 $3$\n\n$a\\geqq 0$ のとき　最小値 $1$\n"
        self.assertNotIn("after-answer", ids(multi))
        # **答** に続く別行の数式・境界条件・小問ごとの散文答は after-answer にしない
        for ok_multi in (
            "**解答**\n\n$x=1$ である。\n\n**答**　$(a,b)$ は\n$$\n(1,2)\n$$\n",
            "**解答**\n\n$x=1$ である。\n\n**答**　$n$ を $20$ で割った余りが $r$ のとき，\n$$\n20r+1\n$$\n",
            "**解答**\n\n$x=1$ である。\n\n**答**\n$$\ny\\geqq 0\n$$\nただし，境界はすべて含む。\n",
            "**解答**\n\n$x=1$ である。\n\n**答**\n\n(1) 光路差は $2nd$。位相差は $0$。\n\n(2) $d=\\dfrac{\\lambda}{4n}$\n",
            "**解答**\n\n$x=1$ である。\n\n**答**　(1) $x=1$\n\n　　　(2) $y=2$\n",
        ):
            self.assertNotIn("after-answer", ids(ok_multi), ok_multi)
        # **答** の後に推論が続く場合は見逃さず after-answer を出す
        for bad_after in (
            "**解答**\n\n$x=1$ である。\n\n**答**　(1) $x=1$\n\n(2) $x=1$ を代入すると $y=2$。よって $y=2$ である。\n",
            "**解答**\n\n$x=1$ である。\n\n**答**\n\n(2) $x=1$ を代入すると $y=2$。よって $y=2$ である。\n",
            "**解答**\n\n$x=1$ である。\n\n**答**\n$$\ny\\geqq 0\n$$\nただし，なぜなら $x=1$ だから。よって成り立つ。\n",
            "**解答**\n\n$x=1$ である。\n\n**答**　$x=1$，\n$$\ny=x+1=2\n$$\n",
        ):
            self.assertIn("after-answer", ids(bad_after, level=STYLE), bad_after)

    def test_bullets(self):
        self.assertIn("bullet", ids(answer("- $x>0$ のとき\n- $x<0$ のとき")))
        self.assertIn("bullet", ids(answer("1. $x>0$ のとき")))
        self.assertNotIn("bullet", ids(answer("[1] $x>0$ のとき，$x=1$ である。")))
        self.assertNotIn("bullet", ids(answer("$$\n\\begin{aligned}\n- x &= 1\n\\end{aligned}\n$$")))

    def test_sections(self):
        for head in ("**方針**", "### 解説", "【別解】", "参考：$x=1$ でもよい。"):
            self.assertIn("sections", ids(answer(head + "\n\n$x=1$ である。"), level=STYLE), head)

    def test_eqno(self):
        self.assertNotIn("eqno-format", ids(GOOD_MATH))
        self.assertIn("eqno-format", ids(answer("$x>1$ ……①\n\n① より")))
        self.assertIn("eqno-format", ids(answer(" $x>1$ ……①\n\n① より")))
        self.assertIn("eqno-paren-digit", ids(answer("　$x>1$　……(1)")))
        self.assertNotIn("eqno-format", ids(answer("　$a=b$　すなわち　$c=d$　……②")))
        mixed = answer("　$x>1$　……①\n\n　$y>1$　……(a)")
        self.assertIn("eqno-mixed", ids(mixed, level=STYLE))
        mix_display = answer("　$x>1$　……①\n\nよって\n\n$$x=2$$\n\nである。")
        self.assertIn("eqno-display-mix", ids(mix_display, level=STYLE))
        # 小問が変われば別の導出（「(1)　…」の見出しでも区切る）
        two = answer("(1)　$x>0$ とおくと\n\n$$x=2$$\n\nである。\n\n(2)　次に\n\n　$y>1$　……①\n\n① より")
        self.assertNotIn("eqno-display-mix", ids(two))
        self.assertIn("eqno-problem", ids(GOOD_MATH, problem="次の ①〜④ から選べ。", level="WARN"))

    def test_memo(self):
        self.assertIn("memo", ids(answer("検算すると $x=2$ で成り立つ。")))
        self.assertIn("memo-file", ids(answer("図は fig1.svg に保存しました。")))
        self.assertIn("desu-masu", ids(answer("式番号は (a) にしています。"), level=STYLE))
        self.assertIn("touten", ids(answer("よって、$x=1$ である。"), level=STYLE))

    def test_code_wrap(self):
        self.assertIn("code-wrap", ids("```markdown\n" + GOOD_MATH + "```\n", level="WARN"))

    def test_alt_and_figure_number(self):
        self.assertIn("alt-text", ids(answer("![解図1 $y=x^2$](fig1.svg)")))
        self.assertNotIn("alt-text", ids(answer("![解図1](fig1.svg)")))
        self.assertIn("fig-number", ids(answer("![図1](fig1.svg)"), problem="下の図のように", level="WARN"))
        self.assertNotIn("fig-number", ids(answer("![解図1](fig1.svg)\n\n問題の図1 より"), problem="図1のように"))

    def test_format_other_skips_markdown_checks(self):
        found = {f["id"] for f in hs.lint_text(IMAGE_ONLY, "math", None, "other")}
        self.assertNotIn("paren-delim", found)
        self.assertNotIn("answer-missing", found)
        self.assertIn("boxed", found)


class TestWords(unittest.TestCase):
    def test_terms_in_use_are_never_flagged(self):
        # 今の学習指導要領・解説・教科書の資料にある語（references/term-sources.md）。前の版は誤りとしていた
        for subject, words in {
            "math": ("多項式を因数分解する", "整式を割る", "原点で直交する", "一意に定まる", "線形計画法", "この写像を考える",
                     "剰余の定理により", "特性方程式", "漸近線は", "一般性を失わない", "角周波数", "放物線形"),
            "physics": ("熱力学第1法則", "熱力学第一法則", "運動量保存則", "電界の強さ", "磁界の向き", "はね返り係数", "はねかえり係数",
                        "反発係数", "角周波数", "周波数", "定在波", "反射率が高い", "コンデンサーの電気量"),
        }.items():
            for word in words:
                self.assertEqual(ids(answer(word + "，$x=1$ である。"), subject), set(), word)

    def test_no_term_is_an_error(self):
        # 用語と範囲の疑いは，一次資料で誤りと示せないので ERROR にしない
        for rid, (level, _subj, _why, _fix) in hs.RULES.items():
            if rid.startswith(("scope-", "term-", "memo")) or rid in ("obvious", "congruence", "iff", "sufficient"):
                self.assertNotEqual(level, "ERROR", rid)

    def test_methods_outside_the_textbook(self):
        for word in ("ロピタルの定理により", "テイラー展開すると", "外積を用いて", "一様収束するから", "極限と積分の順序を交換して",
                     "積分と極限を交換すると", "項別積分すると", "コーシーの平均値の定理より"):
            self.assertIn("scope-word", ids(answer(word + "，$x=1$ である。"), level="WARN"), word)
        for word in ("平均値の定理より", "和の順序を入れ替えて", "極限値を求めると", "はさみうちの原理より", "外積みの箱",
                     "ロピタルの定理は使わずに"):
            self.assertNotIn("scope-word", ids(answer(word + "，$x=1$ である。")), word)
        # 強調や改行で切れていても同じ語とみる
        self.assertIn("scope-word", ids(answer("**ロピタル**の\n定理より，$x=1$ である。")))

    def test_textbook_terms(self):
        """教科書の言い方と違う語は WARN。問題文にある語と，正しい別の言い方には出さない。"""
        for text, subject in (("判定式を $D$ とする。", "math"), ("垂直効力を $N$ とする。", "physics"), ("数学的帰能法で示す。", "math"),
                              ("静摩擦係数は $0.50$ である。", "physics")):
            self.assertIn("term", ids(answer(text), subject, level="WARN"), text)
            self.assertNotIn("term", ids(answer(text), subject, problem=text), text)
        for text, subject in (("多項式 $P(x)$ を整式 $x-1$ で割る。", "math"), ("単振子の周期を求める。素電荷は $e$ である。静電容量は $C$ である。", "physics"),
                              ("等積変化と等圧変化を比べる。", "physics"), ("乗法定理と加法定理を使う。接線ベクトルと法線ベクトルを求める。", "math")):
            self.assertNotIn("term", ids(answer(text), subject), text)

    def test_terms_have_sources(self):
        with open(os.path.join(SKILLS, "high-school-math-answers", "references", "term-sources.md"), encoding="utf-8") as handle:
            rows = dict(re.findall(r"^\| ([^|]+) \| `.+` \| ([^|]+) \|$", handle.read(), re.M))
        with open(os.path.join(SKILLS, "high-school-math-answers", "references", "term-sources.md"), encoding="utf-8") as handle:
            near = dict(re.findall(r"([^：；（）\n]+)（([^）]+)）", handle.read().split("### 1字違いを見る用語")[1]))
        for _, _, right in hs.TERMS:
            self.assertTrue(rows.get(right, "").strip(), right)
        for terms in hs.NEAR_TERMS.values():
            for term in terms.split():
                self.assertTrue(near.get(term, "").strip(), term)

    def test_term_mixups(self):
        bad = "$p\\Rightarrow q$ は真，$q\\Rightarrow p$ は偽である。よって，$p$ は $q$ であるための必要条件である。"
        self.assertIn("term-mixup", ids(answer(bad), level="WARN"))
        self.assertNotIn("term-mixup", ids(answer(bad.replace("必要条件", "十分条件"))))
        self.assertIn("term-mixup", ids(answer("体積が一定であるから，定圧変化である。"), "physics", level="WARN"))
        self.assertNotIn("term-mixup", ids(answer("体積が一定であるから，定積変化である。"), "physics"))

    def test_problem_terms_are_allowed(self):
        text = answer("慣性モーメントを $I$ とする。")
        self.assertIn("scope-word", ids(text, "physics", level="WARN"))
        self.assertNotIn("scope-word", ids(text, "physics", problem="棒の慣性モーメントを I とする"))
        self.assertIn("term-condenser", ids(answer("コンデンサの電気量"), "physics", level=STYLE))
        self.assertNotIn("term-condenser", ids(answer("コンデンサの電気量"), "physics", problem="コンデンサに電池をつなぐ"))


class TestNormalize(unittest.TestCase):
    """TeX の書き方の違いを，規則に入る前に1つの形にそろえる。"""

    def test_same_form(self):
        for group in [
            (r"\dfrac{1}{2}", r"\frac12", r"\tfrac{1}{2}", r"\frac 1 2"),
            (r"\frac{\mathrm{d}x}{\mathrm{d}t}", r"\dfrac{dx}{dt}", r"\frac{\mathrm dx}{\mathrm dt}"),
            (r"\operatorname{arctan}x", r"\arctan x", r"\mathrm{arctan}\,x"),
            (r"\left( x \right)", "(x)", r"\bigl(x\bigr)"),
            (r"a\leq b", r"a \leqq b", r"a\le b", "a≤b"),
            (r"e^{x}", r"\exp(x)", r"\mathrm{e}^x", r"\exp\left(x\right)"),
        ]:
            self.assertEqual(len({hs.norm_tex(x)[0] for x in group}), 1, [hs.norm_tex(x)[0] for x in group])

    def test_positions_are_kept(self):
        for tex in (r"\dfrac{a}{b}+\exp(x)\leq{,}3", r"{}_{5}\mathrm{C}_{2}\times 3^{\circ}"):
            s, pos = hs.norm_tex(tex)
            self.assertEqual(len(s), len(pos))
            self.assertLess(max(pos), len(tex))


class TestCalc(unittest.TestCase):
    """示した数の検算。"""

    def test_wrong_and_right(self):
        for body, subject, rid in [
            ("$\\dfrac{1}{2}+\\dfrac{1}{3}=\\dfrac{2}{5}$", "math", "calc"),
            ("$2\\times9.8=19.8\\ \\mathrm{N}$", "physics", "calc"),
            ("2×9.8=19.8 N", "physics", "calc"),
            ("$5.0\\ \\mathrm{N}=5.0\\ \\mathrm{J}$", "physics", "unit-equation"),
        ]:
            self.assertIn(rid, ids(answer(body + " である。"), subject, level="ERROR"), body)
        for body in ("$2\\times9.8=19.6\\fallingdotseq20\\ \\mathrm{N}$", "$72\\ \\mathrm{km/h}=20\\ \\mathrm{m/s}$", "2×9.8=19.6 N"):
            self.assertFalse(ids(answer(body + " である。"), "physics") & {"calc", "calc-rounded", "calc-scale", "unit-equation"}, body)

    def test_rounded_intermediate_value(self):
        # 1.18 が丸めた値なら，1.41 は丸める前の値（1.1775…）で計算した結果かもしれないので WARN にとどめる
        self.assertIn("calc-rounded", ids(answer("$a\\fallingdotseq1.18$ より $2\\times1.18\\times0.60\\fallingdotseq1.41$ である。"),
                                          "physics", level="WARN"))
        # 丸めた値と示していなければ，確実な計算違い
        self.assertIn("calc", ids(answer("$2\\times1.18\\times0.60\\fallingdotseq1.41$ である。").replace("fallingdotseq1.41", "fallingdotseq1.31"),
                                  "physics", level="ERROR"))

    def test_denied_equation_is_not_an_error(self):
        self.assertNotIn("calc", ids(answer("$1+1=3$ となり矛盾する。")))
        self.assertNotIn("calc", ids(answer("$0=2$ となり，これを満たす実数 $t$ は存在しない。")))
        # 判別式などの計算違いは「存在しない」が後に続いていても必ず検出する（P2-3）
        self.assertIn("calc", ids(answer("$D=(-2)^{2}-4\\cdot 1\\cdot 3=-6<0$ より，共有点は存在しない。"), level="ERROR"))


class TestFirstSeenKinds(unittest.TestCase):
    """初めて見る答案で見逃した種類。どれも，誤りの形と，よく似た正しい形を対にして置く。"""

    def test_general_term_needs_the_first_term(self):
        bad = "$S_{n}=n^{2}+1$ より，$a_{n}=S_{n}-S_{n-1}=n^{2}+1-\\{(n-1)^{2}+1\\}=2n-1$ である。"
        self.assertIn("missing-step", ids(answer(bad), level="WARN"))
        self.assertNotIn("missing-step", ids(answer("$n\\geqq2$ のとき，" + bad + "$n=1$ のとき，$a_{1}=S_{1}=2$ である。")))

    def test_solutions_are_put_back(self):
        problem = "連立方程式 $2x+y=7$，$x-y=2$ を解け。"
        text = "**解答**\n\n$2x+y=7$，$x-y=2$ の辺々を加えると $3x=9$ である。\n\n**答**　$x=3$，$y={}$\n"
        self.assertIn("root", ids(text.format(2), problem=problem, level="WARN"))
        self.assertEqual(ids(text.format(1), problem=problem) & {"root", "calc"}, set())

    def test_symbols_in_the_problem_are_allowed(self):
        text = answer("$A^{c}$ の要素を求める。")
        self.assertIn("symbol", ids(text, level="WARN"))
        self.assertNotIn("symbol", ids(text, problem="$A$ の補集合を $A^{c}$ とする。"))

    def test_quantity_and_unit(self):
        self.assertIn("unit-quantity", ids(answer("消費電力は $P=60\\ \\mathrm{J}$ である。"), "physics"))
        self.assertNotIn("unit-quantity", ids(answer("消費電力は $P=60\\ \\mathrm{W}$ である。"), "physics"))
        self.assertNotIn("unit-quantity", ids(answer("鉛直下向きに重力 $2mg$ がはたらく。"), "physics"))

    def test_significant_figures(self):
        problem = "質量 $2.0\\ \\mathrm{kg}$ の物体に $3.0\\ \\mathrm{N}$ の力を加える。加速度の大きさを求めよ。"
        text = "**解答**\n\n運動方程式より $a=\\dfrac{3.0}{2.0}=1.5\\ \\mathrm{m/s^{2}}$ である。\n\n**答**　$%s\\ \\mathrm{m/s^{2}}$\n"
        self.assertIn("sigfig", ids(text % "1.5000", "physics", problem=problem))
        self.assertNotIn("sigfig", ids(text % "1.5", "physics", problem=problem))

    def test_right_lines_that_were_misread(self):
        """初めて見る答案で誤って出した形。"""
        for line in ("$W=3.0\\times3.43=1.0\\times10\\ \\mathrm{J}$ である。",                     # 指数を省いた 1.0×10
                     "(1/2) m v² = 0.25 → v² = 1.0 → v = 1.0 m/s",                            # → の後は別の式
                     "λ = v/f = 2.0×10⁸ m/s ÷ 5.0×10¹⁴ Hz = 4.0×10⁻⁷ m，v = 2.0×10⁸ m/s，f = 5.0×10¹⁴ Hz",
                     "$C=4.7\\ \\mu\\mathrm{F}=4.7\\times10^{-6}\\ \\mathrm{F}$ である。"):
            self.assertEqual(ids(answer(line), "physics") & {"calc", "calc-scale", "unit-quantity", "unit-equation", "root"}, set(), line)
        for line in ("$(x-1)-(x-4)=7$，すなわち $3=7$ となり，解はない。",
                     "真数は正であるから $x>1$。$\\log_{2}(x-1)+\\log_{2}(x+1)=\\log_{2}(x-1)(x+1)=\\log_{2}(x^{2}-1)$ である。",
                     "$$\n\\int_{0}^{x}t\\,dt\n>\\frac{x^{2}}{3}\n$$",
                     "$v_{\\max}=\\dfrac{mg\\sin\\theta}{k}\\sqrt{\\dfrac{k}{m}}=g\\sin\\theta\\sqrt{\\dfrac{m}{k}}$",
                     "$\\sin\\dfrac{\\pi}{6}\\sqrt{3}=\\dfrac{\\sqrt{3}}{2}$",
                     "$\\cos\\dfrac{\\pi}{3}\\sqrt{2}=\\dfrac{\\sqrt{2}}{2}$",
                     "$\\sin\\dfrac{2}{3}\\pi\\sqrt{3}=\\dfrac{3}{2}$",
                     "$\\sin 30^{\\circ}\\sqrt{3}=\\dfrac{\\sqrt{3}}{2}$",
                     "$\\tan\\dfrac{\\pi}{3}\\sqrt{3}=3$",
                     "$\\sin\\theta_{1}\\sqrt{\\dfrac{m}{k}}=\\sin\\theta_{1}\\sqrt{\\dfrac{m}{k}}$",
                     "$\\cos\\dfrac{1}{2}\\sqrt{8}=\\cos\\sqrt{2}$",
                     "$\\sin\\sqrt{2}\\sqrt{3}=\\sin\\sqrt{6}$",
                     "$\\sin\\dfrac{\\sqrt{2}}{2}\\sqrt{2}=\\sin 1$",
                     "$\\log_{2}4\\sqrt{2}=\\dfrac{5}{2}$",
                     "$\\log 2\\sqrt{2}=\\dfrac{3}{2}\\log 2$",
                     "$\\log_{3}9\\sqrt{3}=\\dfrac{5}{2}$",
                     "$\\log_{10}2\\sqrt{5}=\\log_{10}2+\\dfrac{1}{2}\\log_{10}5$",
                     "$\\dfrac{1}{2}\\log 12=\\log 2\\sqrt{3}$"):
            self.assertEqual(ids(answer(line)) & {"calc", "algebra", "display-blank"}, set(), line)
        # 対数＋根号・三角関数＋根号の誤計算は見逃さず calc ERROR にする
        for bad_log in ("$\\log_{2}4\\sqrt{2}=2\\sqrt{2}$",
                        "$\\log 2\\sqrt{2}=\\sqrt{2}\\log 2$",
                        "$\\sin\\dfrac{\\pi}{6}\\sqrt{3}=\\dfrac{1}{2}$",
                        "$\\sin 30^{\\circ}\\sqrt{3}=\\dfrac{3}{2}$"):
            self.assertIn("calc", ids(answer(bad_log), level="ERROR"), bad_log)
        # 隣り合う文中数式 $a$$b$ や，複数行 $$ を閉じた直後に本文が続く行でも，後続の引用行（>）を引き続き除外する
        self.assertNotIn("scope-arc", ids(answer("$a$$b$\n> $\\arcsin x$ を求める。\n")))
        self.assertNotIn("scope-arc", ids(answer("$$\nx=1$$ である。\n> $\\arcsin x$ を求める。\n")))
        # 三角関数単体の値（無次元）は unit-missing にせず，積を含む物理量の単位抜けは見逃さない
        self.assertNotIn("unit-missing", ids(answer("張力は $\\cos\\theta=-1$ となる最高点で最小となる。"), "physics"))
        for bad_unit in ("張力は $\\cos\\theta\\times 9.8=4.9$ である。", "張力は $\\sin\\theta\\cdot mg=4.9$ となる。"):
            self.assertIn("unit-missing", ids(answer(bad_unit), "physics", level="WARN"), bad_unit)
        self.assertIn("calc", ids(answer("$W=3.0\\times3.43=1.2\\times10\\ \\mathrm{J}$ である。"), "physics"))
        self.assertIn("calc-scale", ids(answer("$C=4.7\\ \\mu\\mathrm{F}=4.7\\times10^{-5}\\ \\mathrm{F}$ である。"), "physics"))


class TestFix(unittest.TestCase):
    def test_fix_changes_only_form(self):
        src = answer("よって、$a\\le b$，$\\frac{1}{2}$，$\\ln x$，$\\boxed{3}$ である。`\\le`")
        new, n = hs.fix_text(src, "math")
        self.assertGreater(n, 0)
        self.assertIn("よって，$a\\leqq b$，$\\dfrac{1}{2}$，$\\log x$，$3$ である。`\\le`", new)
        self.assertEqual(hs.fix_text(new, "math"), (new, 0))
        self.assertEqual(ids(new), set())

    def test_fix_is_stable_on_the_evalset(self):
        for item in evaluate.correct_items() + evaluate.wrong_items():
            once, _ = hs.fix_text(item.body, item.subject, item.problem)
            self.assertEqual(hs.fix_text(once, item.subject, item.problem)[0], once, item.name)

            def solid(text):
                return {(f["level"], f["id"]) for f in hs.lint_text(text, item.subject, item.problem) if f["level"] != STYLE and f["id"] not in hs.FIXABLE}
            self.assertEqual(solid(once), solid(item.body), item.name)

    def test_fix_command_writes_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "answer.md")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(GOOD_MATH.replace("$x>1$", "$x\\ge 1$"))
            proc = subprocess.run([sys.executable, MATH_SCRIPT, "lint", "--subject", "math", "--fix", path], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout)
            with open(path, encoding="utf-8") as handle:
                self.assertIn("$x\\geqq 1$", handle.read())
            proc = subprocess.run([sys.executable, MATH_SCRIPT, "lint", "--subject", "math", "--fix", "-"], input="x", capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)


class TestEvalset(unittest.TestCase):
    """評価セットでの誤検出と見逃し。悪くなったら落ちる。数は tests/evaluate.py が出す。"""

    @classmethod
    def setUpClass(cls):
        cls.result = evaluate.measure(hs)
        with open(evaluate.BASELINE, encoding="utf-8") as handle:
            cls.base = json.load(handle)

    def test_no_error_on_correct_answers(self):
        self.assertEqual(self.result["false"]["ERROR"], {}, "\n".join(self.result["details"]))

    def test_not_worse_than_baseline(self):
        show = evaluate.report(self.result) + "\n" + "\n".join(self.result["details"])
        for rid, n in self.result["false"]["WARN"].items():
            self.assertLessEqual(n, self.base["false"]["WARN"].get(rid, 0), "誤検出が増えた：{}\n{}".format(rid, show))
        for kind, (miss, total) in self.result["missed"].items():
            old_miss, old_total = self.base["missed"].get(kind, [0, 0])
            self.assertLessEqual(miss, old_miss, "見逃しが増えた：{}\n{}".format(kind, show))
            self.assertGreaterEqual(total, old_total, "誤りの例が減った：{}".format(kind))

    def test_missed_at_most_one_in_ten(self):
        for kind, (miss, total) in self.result["missed"].items():
            if kind != "数を1つ変えた式":      # 読めない式（複素数，成分の組など）を含む。check-rules.md の「見つけられない誤り」
                self.assertLessEqual(miss, total / 10, kind)

    def test_expected_rules_exist(self):
        for item in evaluate.wrong_items():
            self.assertTrue(item.expect and item.expect <= set(hs.RULES), item.name)

    def test_one_second_per_answer(self):
        longest = max(evaluate.correct_items(), key=lambda x: len(x.body))
        start = time.process_time()
        hs.lint_text(longest.body, longest.subject, longest.problem)
        self.assertLess(time.process_time() - start, 1.0, longest.name)


class TestPhysics(unittest.TestCase):
    def test_units(self):
        p = "physics"
        self.assertEqual(ids(answer("$v=3.0\\ \\mathrm{m/s}$，$R=10\\ \\Omega$，$v_{\\mathrm{A}}=2.0\\ \\mathrm{m/s}$"), p)
                         & {"unit-italic", "unit-nospace"}, set())
        self.assertIn("unit-italic", ids(answer("$v=3.0\\ m/s$"), p))
        self.assertIn("unit-italic", ids(answer("$v=3.0 m/s$"), p))
        self.assertIn("unit-nospace", ids(answer("$v=3.0\\mathrm{m/s}$"), p))
        self.assertIn("unit-nospace", ids(answer("$Q=5.0\\times10^{2}\\mathrm{J}$"), p))
        self.assertNotIn("unit-italic", ids(answer("$2mv$，$v_{1}$"), p))
        self.assertIn("unknown-macro", ids(answer("$\\SI{3}{m}$"), p))

    def test_derivatives(self):
        p = "physics"
        self.assertIn("scope-calculus", ids(answer("$v=\\dfrac{dx}{dt}$"), p))
        self.assertNotIn("scope-calculus", ids(answer("$v=\\dfrac{\\Delta x}{\\Delta t}$，$\\dfrac{d}{L}$"), p))
        self.assertIn("scope-calculus", ids(answer("$m\\ddot{x}=-kx$"), p))
        self.assertIn("scope-calculus", ids(answer("$W=\\int F\\,dx$"), p))
        self.assertNotIn("scope-calculus", ids(answer("$0.\\dot{3}$")))  # 数学の循環小数

    def test_blank_symbol(self):
        self.assertIn("text-blank", ids(answer("$\\text{ア}=mg\\sin\\theta$"), "physics"))
        self.assertNotIn("text-blank", ids(answer("アは $mg\\sin\\theta$ である。"), "physics"))


class TestExamplesInReferences(unittest.TestCase):
    """references/examples.md の見本（正本）に ERROR が出ないこと。"""

    def _examples(self, path):
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        for part in text.split("\n---\n"):
            if "**問題**" not in part:
                continue
            start = part.index("\n", part.index("**問題**"))
            body = re.split(r"\n\*\*この例で守っている点\*\*", part[start:])[0]
            yield part[:start], body

    def test_examples(self):
        for subject, rel in (("math", "high-school-math-answers"), ("physics", "high-school-physics-answers")):
            path = os.path.join(SKILLS, rel, "references", "examples.md")
            n = 0
            for problem, body in self._examples(path):
                n += 1
                mode = "answer-only" if "答案のみ" in problem else "standard"
                errors = [f for f in hs.lint_text(body, subject, problem, mode=mode) if f["level"] == "ERROR"]
                self.assertEqual(errors, [], "{} の見本 {} の ERROR: {}".format(rel, n, errors))
            self.assertGreater(n, 1)


class TestRulesAreTheSource(unittest.TestCase):
    """機械的に判定できる規則は hs_check.py が正本。SKILL.md・references に二重に書かない。"""

    def _read(self, rel):
        with open(os.path.join(SKILLS, rel), encoding="utf-8") as handle:
            return handle.read()

    def test_every_rule_says_why_and_fix(self):
        self.assertTrue({v[0] for v in hs.RULES.values()} == set(hs.LEVELS))
        rows = [(k, v[2], v[3]) for k, v in hs.RULES.items() if k != "scope-word"] + [(w[0], "範囲外", w[2]) for w in hs.SCOPE_WORDS]
        for rid, why, fix in rows:
            self.assertTrue(why and fix, rid)
            self.assertNotIn("\n", why + fix, rid)
            self.assertIn(" → ", hs.message(why, fix))

    def test_lint_messages_carry_why_and_fix(self):
        for f in hs.lint_text(IMAGE_ONLY, "math"):
            self.assertIn(" → ", f["message"], f["id"])

    def test_generated_rule_lists_are_current(self):
        for subject, rel in (("math", "high-school-math-answers"), ("physics", "high-school-physics-answers")):
            self.assertEqual(self._read(rel + "/references/check-rules.md"), hs.rules_markdown(subject),
                             "{}/references/check-rules.md が古い。hs_check.py rules --subject {} で作り直す".format(rel, subject))

    def test_skill_text_does_not_repeat_checked_rules(self):
        # 検査が教える記号・書式の細かい規則を SKILL.md に戻さない（二重管理の防止）
        for rel in ("high-school-math-answers/SKILL.md", "high-school-physics-answers/SKILL.md"):
            text = self._read(rel)
            for token in ("\\boxed", "\\leqq", "\\dfrac", "\\binom", "\\therefore", "……①"):
                self.assertNotIn(token, text, "{} に {}".format(rel, token))

    # 書いた後に記号・言い回しの差し替えだけで直せる規則は hs_check.py だけに書く。
    # 規則ごとに，SKILL.md・references で同じ禁止を書き直したときに現れる語を持たせる。
    DOUBLE = {
        "aligned-anchor": r"関係記号の手前に整列点を置く", "env-pair": r"aligned の開始と終了が対応",
        "aligned-guide": r"整列点が1つもない",
        "boxed": r"\\boxed", "ineq": r"\\(?:le|ge|leq|geq)(?![A-Za-z])|[≤≥]|≦\s*≧", "implies": r"\\implies",
        "iff": r"本当に同値|同値の(?:とき|ところ)だけ", "binom": r"\\binom",
        "symbol": r"\\forall|\\exists|[∀∃]|\\prod|総乗|\\mathbb|白抜き|数の集合は記号|\\(?:lnot|land|lor)(?![A-Za-z])|\\langle|\\Vert|二重線"
                  r"|\\(?:cot|sec|csc|exp)(?![A-Za-z])|\\l(?:floor|ceil)|\\nmid|\\(?:gcd|lcm)|\\bmod|\\Pi_|\\mapsto|\\(?:qed|blacksquare)|∎|:=|\\triangleq",
        "bold-vector": r"\\(?:mathbf|boldsymbol|bm)(?![A-Za-z])|太字", "scope-hyperbolic": r"\\(?:sinh|cosh|tanh)", "ln": r"\\ln(?![A-Za-z])",
        "cond-prob": r"P\(B\s*(?:\||\\mid)", "max-min": r"\\(?:max|min)(?![A-Za-z])", "column-vector": r"pmatrix|縦ベクトル", "approx": r"\\(?:approx|simeq|sim)(?![A-Za-z])",
        "therefore": r"\\(?:therefore|because)|[∴∵]", "qed": r"\\(?:square|blacksquare)|[□■]", "words-en": r"s\.t\.|Q\.E\.D|w\.l\.o\.g", "phi": r"\\phi(?![A-Za-z])",
        "env": r"`align`|\\begin\{(?:align|equation|eqnarray|gather)\*?\}", "tag-label": r"\\(?:tag|label|eqref)(?![A-Za-z])",
        "macro-def": r"\\(?:newcommand|renewcommand|DeclareMathOperator)", "unknown-macro": r"\\n[CP]r|tabular|siunitx|\\(?:si|SI|celsius)(?![A-Za-z])",
        "brace-pair": r"波括弧の対応", "vec-subscript": r"矢印の外",
        "double-script": r"上付きが(?:二重|2つ)", "term-condenser": r"コンデンサ(?!ー)",
        "frac": r"`\\frac`|\\frac は", "circled-in-math": r"(?:丸数字|①).{0,12}数式の外", "table-pipe": r"縦線を書かない|縦線 `?\|`? が区切り",
        "text-blank": r"空欄の記号.{0,6}(?:数式|式)に|\\text\{[ァ-ヶ]\}", "displaystyle": r"displaystyle`? ?を付け",
        "unit-italic": r"単位は立体", "unit-nospace": r"数値と単位の間", "dollar-unclosed": r"閉じ忘れ",
        "display-blank": r"\$\$ の中に空行", "code-wrap": r"コードブロックで囲", "bullet": r"箇条書きを使わない|\(i\)\(ii\)・\[1\]\[2\] で区切",
        "answer-inline": r"独立した行",
        "check-line": r"件数だけ", "sections": r"方針・解説・別解・参考", "eqno-format": r"`[^`]*……①`", "eqno-paren-digit": r"小問(?:の)?番号と紛れ",
        "eqno-mixed": r"1題(?:の中で|を通して)変え", "eqno-display-mix": r"字下げの形にそろえ",
        "memo": r"検算は出力前|検算の過程|本文には書いていない", "desu-masu": r"「である」体", "touten": r"「，」「。」",
        "alt-text": r"代替テキスト", "fig-number": r"解図1，解図2|裸で書",
    }
    # 解き方に関わる規則（指摘されると解き方からやり直しになる）。SKILL.md の解き方の禁止と references に残す
    METHOD = {"scope-word", "scope-lhopital", "scope-taylor", "scope-cross", "scope-plane", "scope-partial", "scope-arc", "scope-complex-exp",
              "scope-landau", "scope-det", "scope-calculus", "scope-transient", "scope-rotation", "scope-course",
              "congruence", "sufficient", "obvious", "memo-scope",
              # 計算・単位・論理：答案の中身の誤り
              "calc", "calc-rounded", "calc-scale", "unit-equation", "unit-missing", "unit-quantity", "sigfig", "algebra", "derivative", "root",
              "missing-step", "term", "term-mixup", "log-domain", "am-gm-equality", "square-check", "divide-zero", "gauss-misuse"}
    # 語で見分けにくいか，書く前に知っておく必要があって本文に残すもの（memo-file は SKILL.md の「答案の前後に作業報告を書かない」，
    # eqno-problem は notation.md 13節の系列の表，answer-missing は答案の形の説明として残す）
    UNGUARDED = {"text-long", "text-unit", "paren-delim", "answer-missing",
                 "answer-missing-proof", "after-answer", "kaitou-missing", "eqno-problem", "memo-file", "svg-missing"}

    def _skill_lines(self):
        for rel in ("high-school-math-answers", "high-school-physics-answers"):
            names = ["SKILL.md"] + ["references/" + n for n in sorted(os.listdir(os.path.join(SKILLS, rel, "references")))
                                    if n.endswith(".md") and n not in ("check-rules.md", "term-sources.md")]
            for name in names:
                for i, line in enumerate(self._read(rel + "/" + name).splitlines(), 1):
                    # 検査へ委ねる行（「…は hs_check.py が検査する」）は規則の書き直しではない
                    if not re.search(r"hs_check\.py|check-rules\.md|検査が", line):
                        yield "{}/{}:{}".format(rel, name, i), name, line

    def test_every_rule_is_classified(self):
        self.assertEqual(set(hs.RULES), set(self.DOUBLE) | self.METHOD | self.UNGUARDED,
                         "新しい規則は DOUBLE（差し替えで直せる）・METHOD（解き方）・UNGUARDED のどれかに入れる")
        self.assertFalse(set(self.DOUBLE) & (self.METHOD | self.UNGUARDED))

    def test_skill_and_references_do_not_repeat_checked_rules(self):
        # 差し替えで直せる規則（記号・命令・書式・用語）は hs_check.py のメッセージが正本。本文・references に書き直さない
        found = []
        for where, name, line in self._skill_lines():
            for rid, pattern in self.DOUBLE.items():
                if rid == "sections" and name == "SKILL.md":
                    continue  # 「求められない限り方針・解説・別解・参考は書かない」は SKILL.md の目的に1か所だけ置く
                if re.search(pattern, line):
                    found.append("{} [{}] {}".format(where, rid, line.strip()[:60]))
        self.assertEqual(found, [], "hs_check.py の規則と同じ内容が残っている（例はメッセージへ移す）")

    def test_skill_text_lists_forbidden_methods(self):
        # 解き方の禁止は書く前に知っている必要があるので，SKILL.md 本文に短い一覧で置く（版 D'）
        wants = {"high-school-math-answers/SKILL.md": ("ロピタル", "テイラー展開", "外積", "逆三角関数", "一様収束", "順序交換", "コーシーの平均値の定理"),
                 "high-school-physics-answers/SKILL.md": ("微分方程式", "外積", "慣性モーメント", "ガウスの法則", "複素インピーダンス")}
        for rel, tokens in wants.items():
            text = self._read(rel)
            for token in tokens:
                self.assertIn(token, text, "{} に {} の禁止がない".format(rel, token))

    def test_descriptions_are_short(self):
        import re
        for rel in ("high-school-math-answers/SKILL.md", "high-school-physics-answers/SKILL.md"):
            desc = re.search(r"^description: (.*)$", self._read(rel), re.M).group(1)
            self.assertLessEqual(len(desc), 200, rel)
            self.assertIn("問題", desc)

    # 版 C までの references の表（forbidden.md 5節・notation.md 13節・notation-units.md 10節）にあった命令。
    # 表は hs_check.py に移したので，ここに固定して，どれも検査されることを確かめる。
    TOKENS = {
        "math": ["\\prod", "\\forall", "\\exists", "\\binom{n}{r}", "\\mathbb{R}", "\\land", "\\lor", "\\lnot",
                 "\\langle", "\\rangle", "\\Vert", "\\mathbf{a}", "\\boldsymbol{a}", "\\arcsin", "\\sinh", "\\cot",
                 "\\sec", "\\csc", "\\ln", "\\exp", "\\lfloor", "\\rfloor", "\\lceil", "\\rceil", "\\partial", "\\nabla",
                 "\\nmid", "\\gcd", "\\bmod", "\\max", "\\min", "\\begin{pmatrix}", "\\mapsto", "\\sim", "\\approx",
                 "\\therefore", "\\because", "\\square", "\\newcommand", "\\def", "\\renewcommand", "\\nCr", "\\C",
                 "\\bm{a}", "\\vector", "\\begin{align}", "\\begin{equation}", "\\begin{eqnarray}", "\\label", "\\ref",
                 "\\eqref", "\\tag", "\\text{①}", "\\text{㋐}", "\\vec{e_1}", "\\phi", "\\begin{tabular}", "\\mbox",
                 "\\hbox", "\\textcircled{1}"],
        "physics": ["\\text{ア}=mg\\sin\\theta", "\\vec{v_A}", "\\si{}", "\\SI{}{}", "\\unit{}", "\\celsius",
                    "\\ohm", "\\bm{F}", "\\boldsymbol{F}", "\\mathbf{F}", "\\dot{x}", "\\ddot{x}", "\\approx", "\\simeq",
                    "\\sim"],
    }

    def test_former_reference_tables_are_covered(self):
        for subject, tokens in self.TOKENS.items():
            base = ids(answer("$x$ である。"), subject)
            for token in tokens:
                found = ids(answer("$" + token + "$ である。"), subject) - base
                self.assertTrue(found, "{} の {} を検査していない".format(subject, token))

    def test_rules_command(self):
        proc = subprocess.run([sys.executable, MATH_SCRIPT, "rules", "--subject", "physics"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("微分方程式", proc.stdout)


class TestVersions(unittest.TestCase):
    """同時に配るものの版は1つ：plugin.json・marketplace.json・README のバッジ・各 SKILL.md・hs_check.py。"""

    def test_versions_agree(self):
        def read(*rel):
            with open(os.path.join(ROOT, *rel), encoding="utf-8") as handle:
                return handle.read()

        found = {".claude-plugin/plugin.json": json.loads(read(".claude-plugin", "plugin.json"))["version"]}
        plugins = json.loads(read(".claude-plugin", "marketplace.json"))["plugins"]
        self.assertEqual(len(plugins), 1)
        found[".claude-plugin/marketplace.json"] = plugins[0]["version"]
        badge = re.search(r"img\.shields\.io/badge/version-([0-9][^-]*)-", read("README.md"))
        self.assertTrue(badge, "README.md に版のバッジがない")
        found["README.md のバッジ"] = badge.group(1)
        skills = sorted(n for n in os.listdir(SKILLS) if os.path.isfile(os.path.join(SKILLS, n, "SKILL.md")))
        self.assertEqual(len(skills), 3)
        for name in skills:
            front = read("skills", name, "SKILL.md").split("\n---\n")[0]
            m = re.search(r'^metadata:\n(?:  .*\n)*?  version: "([^"]+)"$', front, re.M)
            self.assertTrue(m, "{}/SKILL.md の frontmatter に metadata.version がない".format(name))
            found["skills/{}/SKILL.md".format(name)] = m.group(1)
        found["hs_check.py の __version__"] = hs.__version__
        self.assertRegex(found[".claude-plugin/plugin.json"], r"^\d+\.\d+\.\d+$")
        self.assertEqual(len(set(found.values())), 1, "版が食い違っている：{}".format(found))


class TestCopies(unittest.TestCase):
    def test_physics_copy_is_identical(self):
        with open(MATH_SCRIPT, "rb") as a, open(PHYS_SCRIPT, "rb") as b:
            self.assertEqual(hashlib.sha256(a.read()).hexdigest(), hashlib.sha256(b.read()).hexdigest(),
                             "2つのスキルの scripts/hs_check.py は同じものにする")


class TestRunVerify(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.state = os.path.join(self.tmp, "state")
        self.final = os.path.join(self.tmp, "answer.md")
        with open(self.final, "w", encoding="utf-8") as handle:
            handle.write(IMAGE_ONLY + "\n\\(1+1=3\\)\n")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def cli(self, *args, stdin=None):
        proc = subprocess.run([sys.executable, MATH_SCRIPT] + list(args), input=stdin, capture_output=True,
                              text=True, cwd=self.tmp)
        return proc.returncode, proc.stdout

    def test_cycle(self):
        code, out = self.cli("run", "--subject", "math", "--final", self.final, "--state-dir", self.state)
        self.assertEqual(code, 0)
        first = out.splitlines()[0]
        self.assertIn("1回目", first)
        self.assertRegex(first, r"ERROR [1-9]\d* 件")
        self.assertIn("合格を示すものではありません", out)
        self.assertTrue(os.path.isfile(os.path.join(self.state, ".gitignore")))
        code, out = self.cli("verify", "--final", self.final, "--state-dir", self.state)
        self.assertEqual(code, 0, out)
        self.assertIn("合いました", out.splitlines()[0])
        with open(self.final, "w", encoding="utf-8") as handle:
            handle.write(GOOD_MATH)
        code, out = self.cli("verify", "--final", self.final, "--state-dir", self.state)
        self.assertEqual(code, 1)
        code, out = self.cli("run", "--subject", "math", "--final", self.final, "--state-dir", self.state)
        self.assertIn("2回目", out.splitlines()[0])
        self.assertIn("ERROR 0 件・WARN 0 件", out.splitlines()[0])
        code, out = self.cli("run", "--subject", "math", "--final", self.final, "--state-dir", self.state)
        self.assertIn("前回と同じ最終稿", out.splitlines()[0])
        # ファイルで run し，返す本文を標準入力で verify する
        code, out = self.cli("verify", "--final", "-", "--state-dir", self.state, stdin=GOOD_MATH)
        self.assertEqual(code, 0, out)

    def test_stdin_run(self):
        code, out = self.cli("run", "--subject", "math", "--final", "-", "--state-dir", self.state, stdin=GOOD_MATH)
        self.assertEqual(code, 0)
        code, out = self.cli("verify", "--final", "-", "--state-dir", self.state, stdin=GOOD_MATH + "\n\n")
        self.assertEqual(code, 0, out)
        code, out = self.cli("verify", "--final", "-", "--state-dir", self.state, stdin=GOOD_MATH + "追記\n")
        self.assertEqual(code, 1)

    def test_default_state_dir_is_git_top(self):
        os.makedirs(os.path.join(self.tmp, ".git"))
        sub = os.path.join(self.tmp, "a", "b")
        os.makedirs(sub)
        proc = subprocess.run([sys.executable, MATH_SCRIPT, "run", "--subject", "math", "--final", self.final],
                              capture_output=True, text=True, cwd=sub, env=dict(os.environ, HS_CHECK_STATE_DIR=""))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, ".hs-check", "state.json")))

    def test_lint_exit_code(self):
        code, _ = self.cli("lint", "--subject", "math", self.final)
        self.assertEqual(code, 1)
        code, _ = self.cli("lint", "--subject", "math", "-", stdin=GOOD_MATH)
        self.assertEqual(code, 0)

    def test_alignment_diagnostic_fix_and_warning_exit_status(self):
        bad = answer(r"$$\begin{aligned}A&=B\\=C\end{aligned}$$")
        code, out = self.cli("lint", "--subject", "math", "-", stdin=bad)
        self.assertEqual(code, 0, out)     # 書式だけなら終了コードは 0
        self.assertIn("3行 [aligned-anchor] 式の2行目", out)
        self.assertIn(" → ", out)
        self.assertIn("この行は &=", out)
        fixed = bad.replace("=C", "&=C")
        code, out = self.cli("lint", "--subject", "math", "-", stdin=fixed)
        self.assertEqual(code, 0, out)
        self.assertIn("ERROR 0 件・WARN 0 件", out)
        plain = fixed.replace("&", "")
        code, out = self.cli("lint", "--subject", "math", "-", stdin=plain)
        self.assertEqual(code, 0, out)
        self.assertIn("書式 1 件", out)
        self.assertIn("[aligned-guide]", out)

    def test_figures(self):
        svg = os.path.join(SKILLS, "svg-figures", "examples", "pulley.svg")
        shutil.copy(svg, os.path.join(self.tmp, "fig1.svg"))
        with open(self.final, "w", encoding="utf-8") as handle:
            handle.write(answer("![解図1](fig1.svg)\n\n解図1　滑車にはたらく力。"))
        code, out = self.cli("run", "--subject", "physics", "--final", self.final, "--state-dir", self.state)
        self.assertIn("lint_svg.py を実行した", out)
        with open(self.final, "w", encoding="utf-8") as handle:
            handle.write(answer("![解図1](missing.svg)"))
        code, out = self.cli("run", "--subject", "physics", "--final", self.final, "--state-dir", self.state)
        self.assertIn("svg-missing", out)

    def test_no_pycache(self):
        self.cli("lint", "--subject", "math", self.final)
        for d in (os.path.dirname(MATH_SCRIPT), os.path.dirname(PHYS_SCRIPT)):
            self.assertFalse(os.path.exists(os.path.join(d, "__pycache__")), d)

    def test_lint_output_lists_lines(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            hs.main(["lint", "--subject", "math", self.final])
        self.assertRegex(buf.getvalue(), r"書式\s+\d+行 \[boxed\]")


if __name__ == "__main__":
    unittest.main()
