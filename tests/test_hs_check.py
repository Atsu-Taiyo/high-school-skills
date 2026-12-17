"""hs_check.py のテスト（標準ライブラリの unittest）。

    python3 -B -m unittest discover -s tests -v
"""
import hashlib
import importlib.util
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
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
        found = ids(IMAGE_ONLY, level="ERROR")
        for rid in ("boxed", "ineq", "paren-delim", "frac", "answer-missing"):
            self.assertIn(rid, found)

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
        self.assertIn("iff", ids(answer("$p\\iff q$"), level="WARN"))

    def test_symbols(self):
        for src, rid in [("\\forall x", "forall-exists"), ("\\exists x", "forall-exists"), ("\\prod a_k", "prod"),
                         ("\\binom{n}{r}", "binom"), ("\\phi", "phi"), ("\\ln x", "ln"), ("\\mathbb{R}", "mathbb"),
                         ("e^{i\\theta}", "complex-exp"), ("\\vec{a}\\times\\vec{b}", "vec-cross"),
                         ("P(B\\mid A)", "cond-prob"), ("\\vec{e_1}", "vec-subscript"), ("V'^{2}", "prime-power"),
                         ("\\therefore", "therefore"), ("a\\approx b", "approx"), ("f(x)=x+o(x)", "landau")]:
            self.assertIn(rid, ids(answer("$" + src + "$ である。")), src)
        ok = ids(answer("$\\varphi$，$2\\times 3$，$\\{x\\mid x>0\\}$，$P_{A}(B)$，${V'}^{2}$，$\\vec{e}_1$，"
                        "点 $\\mathrm{O}(0,0)$ である。"))
        self.assertFalse(ok & {"phi", "vec-cross", "cond-prob", "prime-power", "vec-subscript", "landau"}, ok)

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
        self.assertIn("frac", ids(answer("$$y=\\frac{1}{x}$$")))
        for src in ("2^{\\frac{1}{n}}", "x^\\frac12", "a_{\\frac{n}{2}}", "e^{-\\frac{x}{2}}", "\\dfrac{1}{2}"):
            self.assertNotIn("frac", ids(answer("$" + src + "$ である。")), src)

    def test_circled_in_math(self):
        self.assertIn("circled-in-math", ids(answer("$x>1\\quad①$")))
        self.assertIn("circled-in-math", ids(answer("$\\text{①}$")))
        self.assertNotIn("circled-in-math", ids(GOOD_MATH))
        # 直した形の見本はメッセージが持つ（SKILL.md・references には書かない）。見本そのものは検査を通る
        fix = hs.MATH_RULES["circled-in-math"][3]
        self.assertIn("「　$x+y=3$　……①」", fix)
        self.assertFalse(ids(answer("　$x+y=3$　……①\n\n① より $x=2$ である。")) & {"circled-in-math", "eqno-format"})

    def test_table_pipe(self):
        table = "| $x$ | $|x|$ |\n|---|---|\n| $1$ | $1$ |"
        self.assertIn("table-pipe", ids(answer(table)))
        self.assertNotIn("table-pipe", ids(answer("| $x$ | $\\lvert x\\rvert$ |\n|---|---|")))
        self.assertNotIn("table-pipe", ids(answer("$|x|<1$ である。")))

    def test_text(self):
        self.assertNotIn("text-long", ids(answer("$x>0\\ \\text{かつ}\\ y>0$")))
        self.assertIn("text-long", ids(answer("$x>0\\ \\text{であるから両辺を割ると}$"), level="WARN"))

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
        self.assertEqual((missing["id"], missing["level"], missing["line"]), ("aligned-anchor", "ERROR", 5))
        self.assertEqual((moved["id"], moved["level"], moved["line"]), ("aligned-anchor", "ERROR", 6))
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
            hit, = self.findings("$$" + tex + "$$")
            self.assertEqual((hit["id"], hit["level"]), ("aligned-pair", "ERROR"))
        hit, = self.findings(r"$$\begin{aligned}f(1)=1\\g(2)=4\end{aligned}$$")
        self.assertEqual((hit["id"], hit["level"]), ("aligned-guide", "WARN"))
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


class TestGeometryAndPunctuation(unittest.TestCase):
    """字体は文字の綴りでなく役割から判定。句読点は独立した式についてだけ調べる。"""

    def check(self, src, expected=(), subject="math"):
        found = [f for f in hs.lint_text(answer(src), subject)
                 if f["id"] in ("geometry-label", "geometry-quantity", "display-punctuation")]
        self.assertEqual([f["id"] for f in found], list(expected), src)
        for f in found:
            self.assertEqual(f["level"], "ERROR")
            self.assertIn(" → ", f["message"])
            self.assertTrue(f["excerpt"])
        return found

    def test_explicit_names_and_directed_segments(self):
        for src in [r"点 $R$ をとる。", r"交点 $P(x,y)$", r"頂点 $A_{1}$", r"線分 $AB$",
                    r"辺 $BC=a$", r"三角形 $PQR$ の面積", r"角 $ABC$", r"点 $\mathit{Q}$",
                    r"$\triangle ABC$", r"$\angle XYZ=90^{\circ}$", r"$\overrightarrow{AB}=\vec{a}$"]:
            with self.subTest(src=src):
                self.check(src, ["geometry-label"])
        for src in [r"交点を $P(x,y)$ とする。", r"線分を $AB$ で表す。", r"円の中心を $O$ とおく。", r"球の中心 $U$"]:
            self.check(src, ["geometry-label"])
        self.check(r"内心 $I$，重心 $G$，外心 $O$，垂心 $H$", ["geometry-label"] * 4)
        self.check(r"点を $X$ だけ移す。")
        self.check(r"中点を $2$ つとる。")
        self.check(r"信頼区間の中心 $M$ は標本平均と等しい。")
        self.check(r"階級の中心 $X$ を階級値とする。")
        self.check(r"分布の中心を $C$ とし，左右の確率を比較する。")
        hit, = self.check("$$\n  \\angle ABC=60^{\\circ}\n$$", ["geometry-label"])
        self.assertEqual(hit["line"], 4)
        self.assertIn(r"\mathrm", hit["message"])

    def test_explicit_quantities_and_unchanged_endpoints(self):
        for src in [r"半径 $\mathrm{R}$", r"内接円の半径を $\mathrm{r}$ とおく。",
                    r"距離を $\mathrm{r}$ とする。", r"面積を $\mathrm{S}$ とする。",
                    r"辺の長さを $\mathrm{a}$ とする。", r"辺 $\mathrm{BC}$ の長さを $\mathrm{x}$ とおく。",
                    r"$\mathrm{AB}=\mathrm{r}$", r"$\mathrm{a}=\mathrm{BC}$"]:
            with self.subTest(src=src):
                self.check(src, ["geometry-quantity"])
        self.check(r"点 $R$ と半径 $\mathrm{r}$", ["geometry-label", "geometry-quantity"])

    def test_roles_cannot_be_inferred_from_spelling(self):
        for src in [r"点 $\mathrm{R}$，点 $\mathrm{P}_{i}(x,y)$", r"半径 $r$，外接円の半径 $R$",
                    r"半径 $\mathrm{OP}$，辺 $a$，辺 $\mathrm{BC}=a$", r"$\mathrm{AB}=\mathrm{CD}$",
                    r"$\triangle\mathrm{ABC}$，$A=\angle\mathrm{A}$，$a=2R\sin A$",
                    r"$\overrightarrow{\mathrm{AB}}=\vec{a}$，$\vec{u}\perp\vec{v}$",
                    r"右辺 $AB$ は積，得点 $X$ は確率変数。", r"$P(A)$，${}_{n}\mathrm{C}_{r}$",
                    r"$R=AB$，$A+B$，$P(x)$，$r=\sqrt{x^{2}+y^{2}}$",
                    r"長さ $3\,\mathrm{m}$", r"$\mathrm{AB}=2\mathrm{m}$", r"角 $A$ を変数とする。", r"$A\triangle B$"]:
            with self.subTest(src=src):
                self.check(src)

    def test_geometry_model_in_notation(self):
        path = os.path.join(SKILLS, "high-school-math-answers", "references", "notation.md")
        with open(path, encoding="utf-8") as handle:
            example = handle.read().split("**本文と式を一緒に点検する例。**", 1)[1].split("\n\n", 1)[1]
        body = example.split("\n\n上の例では", 1)[0]
        self.assertIn(r"$$\mathrm{OP}=r$$", body)
        self.assertEqual(hs.lint_text(answer(body), "math"), [])
        wrong = body.replace(r"\mathrm{O}", "O").replace(r"\mathrm{P}", "P")
        wrong = wrong.replace("$r$", r"$\mathrm{r}$").replace("=r$$", "=r。$$")
        self.check(wrong, ["geometry-label", "geometry-label", "geometry-quantity", "display-punctuation"])

    def test_scope_of_font_commands_and_point_indices(self):
        for src in [r"半径 $\mathrm R$", r"半径 $\mathrm{R}'$", r"点 $\mathrm{X(u,v)}$", r"$\mathrm{\vec{a}}$",
                    r"$\mathrm{y=f(x)}$", r"$\mathrm{PQ}=2\mathrm{R}\sin\theta$"]:
            with self.subTest(src=src):
                self.check(src, ["geometry-quantity"])
        self.check(r"$\overrightarrow{P_iQ_i}=u\vec{a}$", ["geometry-label"])
        self.check(r"$\vec{AB}=\vec{a}$", ["geometry-label"])
        self.check(r"$\mathrm{PQ}=\mathrm{r}。$", ["display-punctuation", "geometry-quantity"])
        for src in [r"中点 $\mathrm R$，点 $\mathrm X(u,v)$", r"$\mathrm{PQ}=2R\sin\theta$",
                    r"$\overrightarrow{\mathrm{P}_i\mathrm{Q}_i}=u\vec{a}$", r"$\vec{\mathrm{AB}}=\vec{a}$",
                    r"事象 $A$，面積 $S$，確率 $P(k,l)$，球 $K$ の中心 $\mathrm{U}$"]:
            self.check(src)

    def test_question_numbers_proof_marks_and_cases(self):
        for src in [r"(2)　$x=1$。", r"**答**　（２）　$x=1。$", r"$x=2$。$\;\blacksquare$",
                    r"$$x=2。\;\blacksquare$$", r"$x=2$。■", r"$$x=2。■$$", r"$$\begin{cases}x=1,\\y=2。\end{cases}$$"]:
            with self.subTest(src=src):
                self.check(src, ["display-punctuation"])
        self.check(r"(2)　よって $x=1$。")
        self.check(r"$$\begin{cases}x=1,\\y=2,\end{cases}\qquad (a>0)$$")

    def test_punctuation_inside_outside_and_equation_labels(self):
        for src in [r"$$x=1。$$", r"$$x=1$$，", r"\[x=1.\]", r"　$x=1、$　……①",
                    r"　$x=1$。　……①", r"　$x=1$　……①。", r"$$x=1,\tag{A}$$",
                    r"$$x=1．\quad$$", "$$\nx=1. % 末尾\n$$", r"**答**　$x=1$。"]:
            with self.subTest(src=src):
                self.check(src, ["display-punctuation"])

    def test_spacing_and_nested_label_are_not_sentence_marks(self):
        for tail in [r"\,", r"\!", r"\;", r"\:", r"\quad", r"\tag{\mathrm{A}}", r"\,\tag*{(1)}"]:
            with self.subTest(tail=tail):
                self.check("$$x=1。" + tail + "$$", ["display-punctuation"])
                self.check("$$x=1" + tail + "$$")
                self.check(r"$$\left|x\right." + tail + "$$")

    def test_only_last_aligned_row_and_real_source_line(self):
        for end in (r"", r"\\", r"\\[2pt]"):
            src = "$$\\begin{aligned}\nx&=1,\\\\\ny&=2.5，" + end + "\n\\end{aligned}$$"
            hit, = self.check(src, ["display-punctuation"])
            self.assertEqual(hit["line"], 5)
            self.assertIn("2.5，", hit["excerpt"])
            self.check(src.replace("2.5，", "2.5"))

    def test_prose_decimals_tex_and_nested_content_are_preserved(self):
        for src in [r"よって $x=1$。", r"$x=1$，$y=2$。", r"$x=1$，したがって $y=2$。",
                    r"　$x=1$　……①", r"$$\mathrm{P}(x,y),\quad x=1.25$$", r"$$x=1\,$$",
                    r"$$\left.\dfrac{x}{2}\right.$$", r"$$x=1\Bigg.$$",
                    r"$$1,2,3,...$$", r"$$x=1\text{。}$$", r"$$\begin{cases}x=1,\\y=2\end{cases}$$",
                    "$$x=1 % \\angle ABC。\n$$", r"`点 $P$，半径 $\mathrm{r}$，$$x=2。$$`"]:
            with self.subTest(src=src):
                self.check(src)
        self.check("点 $P$，半径 $\\mathrm{r}$\n\n$$x=2。$$", subject="physics")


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
        self.assertIn("answer-missing", ids(proof, "physics", level="ERROR"))

    def test_real_proof_answers_have_no_findings(self):
        for i, text in enumerate(PROOF_ANSWERS, 1):
            self.assertEqual(hs.lint_text(text, "math", PROOF_PROBLEM), [], "証明の答案 {}".format(i))
            self.assertEqual(hs.lint_text(text, "math", None), [], "証明の答案 {}（問題文なし）".format(i))

    def test_after_answer(self):
        self.assertIn("after-answer-check", ids(GOOD_MATH + "\n（確認：$x=2$ を代入すると成り立つ）\n", level="ERROR"))
        self.assertIn("after-answer", ids(GOOD_MATH + "\nこの問題は難しい。\n", level="WARN"))
        sep = GOOD_MATH + "\n---\n\n検査：ERROR 0 件・WARN 0 件\n"
        self.assertFalse(ids(sep) & {"after-answer", "after-answer-check", "bullet", "desu-masu"})
        self.assertIn("check-line", ids(GOOD_MATH + "\n---\n\n検査：ERROR 0 件・WARN 0 件（answer.md に保存，verify 済み）\n", level="WARN"))
        self.assertIn("check-line", ids(GOOD_MATH + "\n---\n\n検査：ERROR 0 件・WARN 0 件\n\nanswer.md に保存しました。\n", level="WARN"))
        self.assertNotIn("check-line", ids(GOOD_MATH + "\n---\n\n**検査**：ERROR 1 件・WARN 2 件\n"))
        multi = "**解答**\n\n$x=1$ である。\n\n**答**\n\n$a<0$ のとき　最小値 $3$\n\n$a\\geqq 0$ のとき　最小値 $1$\n"
        self.assertNotIn("after-answer", ids(multi))

    def test_bullets(self):
        self.assertIn("bullet", ids(answer("- $x>0$ のとき\n- $x<0$ のとき")))
        self.assertIn("bullet", ids(answer("1. $x>0$ のとき")))
        self.assertNotIn("bullet", ids(answer("[1] $x>0$ のとき，$x=1$ である。")))
        self.assertNotIn("bullet", ids(answer("$$\n\\begin{aligned}\n- x &= 1\n\\end{aligned}\n$$")))

    def test_sections(self):
        for head in ("**方針**", "### 解説", "【別解】", "参考：$x=1$ でもよい。"):
            self.assertIn("sections", ids(answer(head + "\n\n$x=1$ である。"), level="WARN"), head)

    def test_eqno(self):
        self.assertNotIn("eqno-format", ids(GOOD_MATH))
        self.assertIn("eqno-format", ids(answer("$x>1$ ……①\n\n① より")))
        self.assertIn("eqno-format", ids(answer(" $x>1$ ……①\n\n① より")))
        self.assertIn("eqno-paren-digit", ids(answer("　$x>1$　……(1)")))
        self.assertNotIn("eqno-format", ids(answer("　$a=b$　すなわち　$c=d$　……②")))
        mixed = answer("　$x>1$　……①\n\n　$y>1$　……(a)")
        self.assertIn("eqno-mixed", ids(mixed, level="WARN"))
        mix_display = answer("　$x>1$　……①\n\nよって\n\n$$x=2$$\n\nである。")
        self.assertIn("eqno-display-mix", ids(mix_display, level="WARN"))
        # 小問が変われば別の導出（「(1)　…」の見出しでも区切る）
        two = answer("(1)　$x>0$ とおくと\n\n$$x=2$$\n\nである。\n\n(2)　次に\n\n　$y>1$　……①\n\n① より")
        self.assertNotIn("eqno-display-mix", ids(two))
        self.assertIn("eqno-problem", ids(GOOD_MATH, problem="次の ①〜④ から選べ。", level="WARN"))

    def test_memo(self):
        self.assertIn("memo", ids(answer("検算すると $x=2$ で成り立つ。")))
        self.assertIn("memo-file", ids(answer("図は fig1.svg に保存しました。")))
        self.assertIn("desu-masu", ids(answer("式番号は (a) にしています。"), level="WARN"))
        self.assertIn("touten", ids(answer("よって、$x=1$ である。"), level="WARN"))

    def test_code_wrap(self):
        self.assertIn("code-wrap", ids("```markdown\n" + GOOD_MATH + "```\n", level="ERROR"))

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
    def test_math_words(self):
        for word in ("ロピタルの定理により", "テイラー展開すると", "外積を用いて", "多項式", "直交する", "一意に定まる"):
            self.assertIn("scope-word", ids(answer(word + "。"), level="ERROR"), word)
        for word in ("直交座標で", "剰余の定理により", "漸近線は"):
            self.assertNotIn("scope-word", ids(answer(word + "。")), word)

    def test_interchange_and_cauchy_words(self):
        for text in ("一様収束するから", "極限と積分の順序を交換して", "積分と極限を交換すると", "項別積分すると",
                     "コーシーの平均値の定理より"):
            self.assertIn("scope-word", ids(answer(text + "，$x=1$ である。"), level="ERROR"), text)
        # 高校の言葉は拾わない
        for text in ("平均値の定理より", "和の順序を入れ替えて", "極限値を求めると", "はさみうちの原理より"):
            self.assertNotIn("scope-word", ids(answer(text + "，$x=1$ である。")), text)

    def test_problem_terms_are_allowed(self):
        self.assertIn("scope-word", ids(answer("2つのベクトルは直交する。")))
        self.assertNotIn("scope-word", ids(answer("2つのベクトルは直交する。"), problem="直交する2つのベクトル"))

    def test_physics_words(self):
        self.assertIn("scope-word", ids(answer("慣性モーメントを $I$ とする。"), "physics", level="ERROR"))
        self.assertNotIn("scope-word", ids(answer("慣性モーメントを $I$ とする。"), "physics",
                                           problem="棒の慣性モーメントを I とする"))
        self.assertIn("scope-word", ids(answer("運動量保存則より"), "physics"))
        self.assertIn("scope-word", ids(answer("コンデンサの電気量"), "physics"))
        self.assertNotIn("scope-word", ids(answer("コンデンサーの電気量"), "physics"))
        self.assertIn("scope-word", ids(answer("電界の強さ"), "physics", level="WARN"))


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
        self.assertIn("si-units", ids(answer("$\\SI{3}{m}$"), p))

    def test_derivatives(self):
        p = "physics"
        self.assertIn("d-dt", ids(answer("$v=\\dfrac{dx}{dt}$"), p))
        self.assertNotIn("d-dt", ids(answer("$v=\\dfrac{\\Delta x}{\\Delta t}$，$\\dfrac{d}{L}$"), p))
        self.assertIn("dot-derivative", ids(answer("$m\\ddot{x}=-kx$"), p))
        self.assertIn("integral", ids(answer("$W=\\int F\\,dx$"), p))
        self.assertNotIn("dot-derivative", ids(answer("$0.\\dot{3}$")))  # 数学の循環小数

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
                errors = [f for f in hs.lint_text(body, subject, problem) if f["level"] == "ERROR"]
                self.assertEqual(errors, [], "{} の見本 {}".format(rel, n))
            self.assertGreater(n, 1)


class TestRulesAreTheSource(unittest.TestCase):
    """機械的に判定できる規則は hs_check.py が正本。SKILL.md・references に二重に書かない。"""

    def _read(self, rel):
        with open(os.path.join(SKILLS, rel), encoding="utf-8") as handle:
            return handle.read()

    def test_every_rule_says_why_and_fix(self):
        rows = [(r[0], r[4], r[5]) for r in hs.RULES] + [(k, v[2], v[3]) for k, v in hs.MATH_RULES.items()] + \
               [(k, v[2], v[3]) for k, v in hs.FORM_RULES.items()] + [(w[0], w[3], w[4]) for w in hs.WORDS]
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
        "aligned-anchor": r"関係記号の手前に整列点を置く", "aligned-pair": r"aligned の開始と終了が対応",
        "aligned-guide": r"整列点が1つもない",
        "geometry-label": r"点名を表す文字だけを", "geometry-quantity": r"量を置いた文字の立体指定を",
        "display-punctuation": r"式末の句読点だけを",
        "boxed": r"\\boxed", "ineq": r"\\(?:le|ge|leq|geq)(?![A-Za-z])|[≤≥]|≦\s*≧", "implies": r"\\implies",
        "iff": r"本当に同値|同値の(?:とき|ところ)だけ", "forall-exists": r"\\forall|\\exists|[∀∃]",
        "prod": r"\\prod|総乗", "binom": r"\\binom", "mathbb": r"\\mathbb|白抜き|数の集合は記号",
        "logic": r"\\(?:lnot|land|lor)(?![A-Za-z])", "langle": r"\\langle", "Vert": r"\\Vert|二重線",
        "bold-vector": r"\\(?:mathbf|boldsymbol|bm)(?![A-Za-z])|太字", "hyperbolic": r"\\(?:sinh|cosh|tanh)",
        "cot-sec-csc": r"\\(?:cot|sec|csc)(?![A-Za-z])", "ln": r"\\ln(?![A-Za-z])", "exp": r"\\exp(?![A-Za-z])",
        "floor-ceil": r"\\l(?:floor|ceil)", "nmid": r"\\nmid", "gcd": r"\\(?:gcd|lcm)", "bmod": r"\\bmod",
        "cond-prob": r"P\(B\s*(?:\||\\mid)", "Pi-perm": r"\\Pi_", "max-min": r"\\(?:max|min)(?![A-Za-z])",
        "pmatrix": r"pmatrix|縦ベクトル", "mapsto": r"\\mapsto", "approx": r"\\(?:approx|simeq|sim)(?![A-Za-z])",
        "therefore": r"\\(?:therefore|because)|[∴∵]", "qed-square": r"\\(?:qed|blacksquare)|∎",
        "defeq": r":=|\\triangleq", "words-en": r"s\.t\.|Q\.E\.D|w\.l\.o\.g", "phi": r"\\phi(?![A-Za-z])",
        "env": r"`align`|\\begin\{(?:align|equation|eqnarray|gather)\*?\}", "tag-label": r"\\(?:tag|label|eqref)(?![A-Za-z])",
        "macro-def": r"\\(?:newcommand|renewcommand|DeclareMathOperator)", "custom-macro": r"\\n[CP]r",
        "tabular": r"tabular", "textcircled": r"textcircled", "mbox": r"\\[mh]box", "vec-subscript": r"矢印の外",
        "prime-power": r"\{[A-Za-z]'\}\^", "si-units": r"siunitx|\\(?:si|SI|degree|celsius)(?![A-Za-z])",
        "frac": r"`\\frac`|\\frac は", "circled-in-math": r"(?:丸数字|①).{0,12}数式の外", "table-pipe": r"縦線を書かない|縦線 `?\|`? が区切り",
        "text-blank": r"空欄の記号.{0,6}(?:数式|式)に|\\text\{[ァ-ヶ]\}", "displaystyle": r"displaystyle`? ?を付け",
        "unit-italic": r"単位は立体", "unit-nospace": r"数値と単位の間", "dollar-unclosed": r"閉じ忘れ",
        "display-blank": r"\$\$ の中に空行", "code-wrap": r"コードブロックで囲", "bullet": r"箇条書きを使わない|\(i\)\(ii\)・\[1\]\[2\] で区切",
        "answer-inline": r"独立した行", "after-answer-check": r"答\*?\*? の後.{0,4}(?:確認|検算|補足)|答の後に確認",
        "check-line": r"件数だけ", "sections": r"方針・解説・別解・参考", "eqno-format": r"`[^`]*……①`", "eqno-paren-digit": r"小問(?:の)?番号と紛れ",
        "eqno-mixed": r"1題(?:の中で|を通して)変え", "eqno-display-mix": r"字下げの形にそろえ",
        "memo": r"検算は出力前|検算の過程|本文には書いていない", "desu-masu": r"「である」体", "touten": r"「，」「。」",
        "alt-text": r"代替テキスト", "fig-number": r"解図1，解図2|裸で書",
    }
    # 解き方に関わる規則（指摘されると解き方からやり直しになる）。SKILL.md の解き方の禁止と references に残す
    METHOD = {"arc-trig", "partial-nabla", "landau", "complex-exp", "vec-cross", "dot-derivative", "d-dt", "integral",
              "congruence", "sufficient", "obvious", "memo-scope"}
    # 語で見分けにくいか，書く前に知っておく必要があって本文に残すもの（memo-file は SKILL.md の「答案の前後に作業報告を書かない」，
    # eqno-problem は notation.md 13節の系列の表，answer-missing は答案の形の説明として残す）
    UNGUARDED = {"longrightarrow-if", "text-long", "text-unit", "unit-maybe", "paren-delim", "answer-missing",
                 "answer-missing-proof", "after-answer", "kaitou-missing", "eqno-problem", "memo-file", "svg-missing"}
    TERM_WHY = ("大学の用語で，教科書の言葉ではない", "教科書の用語と違う")

    def _skill_lines(self):
        for rel in ("high-school-math-answers", "high-school-physics-answers"):
            names = ["SKILL.md"] + ["references/" + n for n in sorted(os.listdir(os.path.join(SKILLS, rel, "references")))
                                    if n.endswith(".md") and n != "check-rules.md"]
            for name in names:
                for i, line in enumerate(self._read(rel + "/" + name).splitlines(), 1):
                    # 検査へ委ねる行（「…は hs_check.py が検査する」）は規則の書き直しではない
                    if not re.search(r"hs_check\.py|check-rules\.md|検査が", line):
                        yield "{}/{}:{}".format(rel, name, i), name, line

    def test_every_rule_is_classified(self):
        rule_ids = {r[0] for r in hs.RULES} | set(hs.MATH_RULES) | set(hs.FORM_RULES)
        self.assertEqual(rule_ids, set(self.DOUBLE) | self.METHOD | self.UNGUARDED,
                         "新しい規則は DOUBLE（差し替えで直せる）・METHOD（解き方）・UNGUARDED のどれかに入れる")
        self.assertFalse(set(self.DOUBLE) & self.METHOD)

    def test_skill_and_references_do_not_repeat_checked_rules(self):
        # 差し替えで直せる規則（記号・命令・書式・用語）は hs_check.py のメッセージが正本。本文・references に書き直さない
        terms = [w[0] for w in hs.WORDS if w[3] in self.TERM_WHY]
        found = []
        for where, name, line in self._skill_lines():
            for rid, pattern in self.DOUBLE.items():
                if rid == "sections" and name == "SKILL.md":
                    continue  # 「求められない限り方針・解説・別解・参考は書かない」は SKILL.md の目的に1か所だけ置く
                if re.search(pattern, line):
                    found.append("{} [{}] {}".format(where, rid, line.strip()[:60]))
            for pattern in terms:
                if re.search(pattern, line):
                    found.append("{} [用語 {}] {}".format(where, pattern, line.strip()[:60]))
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
                 "\\bm", "\\vector", "\\begin{align}", "\\begin{equation}", "\\begin{eqnarray}", "\\label", "\\ref",
                 "\\eqref", "\\tag", "\\text{①}", "\\text{㋐}", "\\vec{e_1}", "\\phi", "\\begin{tabular}", "\\mbox",
                 "\\hbox", "\\textcircled{1}"],
        "physics": ["\\text{ア}=mg\\sin\\theta", "\\vec{v_A}", "\\si{}", "\\SI{}{}", "\\unit{}", "\\degree", "\\celsius",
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
        import json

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
            handle.write(IMAGE_ONLY)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def cli(self, *args, stdin=None):
        proc = subprocess.run([sys.executable, MATH_SCRIPT] + list(args), input=stdin, capture_output=True,
                              text=True, cwd=self.tmp)
        return proc.returncode, proc.stdout

    def test_math_typography_lint_exit_code(self):
        before = answer("点 $P(x,y)$ と半径 $\\mathrm{r}$\n\n$$\\mathrm{OP}=r。$$")
        after = answer("点 $\\mathrm{P}(x,y)$ と半径 $r$\n\n$$\\mathrm{OP}=r$$")
        code, out = self.cli("lint", "--subject", "math", "-", stdin=before)
        self.assertEqual(code, 1, out)
        self.assertIn("ERROR 3 件・WARN 0 件", out)
        for rid in ["geometry-label", "geometry-quantity", "display-punctuation"]:
            self.assertIn(rid, out)
        code, out = self.cli("lint", "--subject", "math", "-", stdin=after)
        self.assertEqual(code, 0, out)
        self.assertIn("ERROR 0 件・WARN 0 件", out)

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
        self.assertEqual(code, 1, out)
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
        self.assertIn("WARN 1 件", out)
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
        self.assertRegex(buf.getvalue(), r"ERROR\s+\d+行 \[boxed\]")


if __name__ == "__main__":
    unittest.main()
