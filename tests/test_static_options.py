"""通常は標準ライブラリのみ。全件は uv run --with sympy python -B -m unittest discover -s tests"""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import evaluate

hs = evaluate.load_checker()


def findings(body, subject="math", **opts):
    return {f["id"]: f["level"] for f in hs.lint_text(body, subject, **opts)}


BODY = "【解答】\n$x=1$ となる。\n**答**　$x=1$\n"
STANDARD = "【方針】\n式を整理する。\n" + BODY
REPORT = "---\n検査：ERROR 0 件・WARN 0 件\n"


class TestMode(unittest.TestCase):
    def test_legacy_is_opt_in(self):
        self.assertIn("kaitou-missing", findings(BODY))
        self.assertIn("sections", findings(STANDARD))
        self.assertNotIn("eqno-undefined", findings("③ より"))

    def test_heads_and_check(self):
        for plan in ("方針", "考え方", "考え方／方針"):
            for note in ("検算", "ポイント", "ポイント／検算"):
                text = STANDARD.replace("方針", plan) + "【" + note + "】\n元の式を満たす。\n"
                self.assertEqual(findings(text + REPORT, mode="standard"), {})
        self.assertEqual(findings(BODY, mode="answer-only"), {})
        self.assertEqual(findings(BODY + REPORT, "physics", mode="answer-only", require_report=True), {})
        # 標準モードの【ポイント】内箇条書きは許容し，【解答】内の箇条書きは引き続き指摘する
        note_bullet = STANDARD + "【ポイント】\n- 境界を確認する。\n- 単位をそろえる。\n"
        self.assertNotIn("bullet", findings(note_bullet, mode="standard"))
        ans_bullet = "【考え方】\n整理する。\n【解答】\n- $x=1$ である。\n**答**　$x=1$\n"
        self.assertIn("bullet", findings(ans_bullet, mode="standard"))

    def test_bad_structure(self):
        for mode, text in [
            ("standard", BODY), ("standard", STANDARD + BODY), ("standard", STANDARD + "【検算】"),
            ("standard", STANDARD + "【別解】\nもう一つの方法"), ("standard", BODY + "【方針】\n後書き"),
            ("answer-only", STANDARD), ("answer-only", "前置き\n" + BODY),
            ("answer-only", BODY + "【ポイント】\n補足"), ("answer-only", "【解答】\n**答**"),
            ("answer-only", BODY + "検算：整合する。"), ("standard", "【方針】\n\n" + BODY),
        ]:
            self.assertEqual(findings(text, mode=mode).get("mode-structure"), "ERROR", text)

    def test_nested_rules_still_run(self):
        ids = findings(STANDARD + "【検算】\nロピタルの定理を使う。\n保存しました。", mode="standard")
        self.assertIn("memo-file", ids)
        self.assertTrue({"scope-lhopital", "scope-word"} & ids.keys())

    def test_footer(self):
        for suffix in ("---\n", REPORT + "補足", REPORT + REPORT, REPORT[4:],
                       REPORT.replace("WARN", "書式"), REPORT + REPORT[4:]):
            self.assertIn("mode-report", findings(BODY + suffix, mode="answer-only"))
        self.assertIn("mode-report", findings(BODY, mode="answer-only", require_report=True))
        self.assertIn("mode-count", findings(BODY + REPORT.replace("WARN 0", "WARN 3"), mode="answer-only"))
        wrong = BODY.replace("$x=1$ となる。", "式② より")
        self.assertEqual(findings(wrong + REPORT.replace("ERROR 0", "ERROR 1"), mode="answer-only"),
                         {"eqno-undefined": "ERROR"})

    def test_cli_record(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            f = Path(folder) / "answer.md"
            f.write_text(BODY + REPORT, encoding="utf8")
            args = ["--state-dir", folder, "--final", str(f)]
            opts = ["--subject", "physics", "--mode", "answer-only", "--require-report", "--dim", "x=1"]
            for _ in range(2):
                self.assertEqual(hs.main(["run"] + args + opts), 0)
            self.assertEqual(hs.main(["verify"] + args), 0)
            entries = json.loads((Path(folder) / "state.json").read_text(encoding="utf8"))["entries"]
            runs = next(iter(entries.values()))["runs"]
            self.assertEqual(len(runs), 2)
            self.assertTrue(runs[-1]["same"])
            self.assertEqual(runs[-1]["options"]["mode"], "answer-only")
            self.assertEqual(runs[-1]["errors"], 0)


class TestReasoning(unittest.TestCase):
    def test_references(self):
        body = "　$x=2$　……①\n　$y=4$　……②\n"
        self.assertEqual(findings(body + "① と ③ より", logic=True),
                         {"eqno-undefined": "ERROR", "eqno-unused": "WARN", "answer-missing": hs.STYLE,
                          "kaitou-missing": hs.STYLE})
        self.assertNotIn("eqno-unused", findings(body + "① を ② に代入する。", logic=True))
        self.assertIn("eqno-duplicate", findings(body + body, logic=True))
        self.assertIn("eqno-unused", findings("　$y=4$　……(a)", logic=True))
        self.assertIn("eqno-undefined", findings("① より", logic=True))
        self.assertIn("eqno-undefined", findings("式② を使う。", logic=True))

    def test_non_refs(self):
        for text in ("① より", "図② より", "条件② から", "選択肢③ より", "②（東向き）",
                     "状態① から状態② へ変化する。", "過程① より", "区間① より", "グラフ① より", "仮定① より",
                     "> ③ より\n", "\x60② から\x60", r"$$x=3\cdots②$$" + "\n② より"):
            self.assertNotIn("eqno-undefined", findings(text, problem="①を示せ。", logic=True), text)

    def test_case_scopes(self):
        self.assertIn("case-number", findings("[1] $x>0$ のとき\n[3] $x<0$ のとき", logic=True))
        self.assertIn("case-number", findings("[1]\n[1]", logic=True))
        self.assertNotIn("case-number", findings("(1)\n[1]\n[2]\n(2)\n[1]\n[1]， [2] より", logic=True))

    def test_equivalence_with_and_without_reason(self):
        chain = r"$x=1\Leftrightarrow y=2\Leftrightarrow z=3$"
        self.assertIn("arrow-chain", findings(chain, logic=True))
        self.assertNotIn("arrow-chain", findings("必要十分条件は " + chain, logic=True))
        self.assertNotIn("iff-cancel", findings(r"$x(x)=0\Leftrightarrow x=0$", logic=True))

    def test_arrows(self):
        self.assertIn("arrow-chain", findings(r"$x=1\Rightarrow y=2\Rightarrow z=3$", logic=True))
        self.assertNotIn("arrow-chain", findings(r"$x=1\Rightarrow x^2=1$", logic=True))
        self.assertNotIn("arrow-chain", findings(r"$A\Rightarrow B\Rightarrow C$", logic=True))
        self.assertIn("iff", findings(r"$x^2=4\Leftrightarrow x=2$", logic=True))
        cancel = r"$x(x-3)=0\Leftrightarrow x-3=0$"
        self.assertIn("iff-cancel", findings(cancel, logic=True))
        self.assertNotIn("iff-cancel", findings(r"$x\neq0$ ならば " + cancel, logic=True))

    def test_optional_rules_on_existing_correct_set(self):
        for item in evaluate.correct_items():
            doc = hs.Doc(item.body, item.problem, item.subject)
            hs._check_references(doc, item.subject)
            if item.subject == "physics":
                hs._check_dimensions(doc, hs.Checker(doc, item.subject), ())
            self.assertEqual(doc.findings, [], item.name)


class TestDimensions(unittest.TestCase):
    def bad(self, formula, problem=None, *annotations):
        return "symbol-dimension" in findings("$" + formula + "$", "physics", dimensions=True,
                                             problem=problem, dim=list(map(hs._dim_arg, annotations)))

    def test_right(self):
        for f in (r"v=v_0+at", r"x=v_0t+\dfrac{1}{2}at^2", "v=0", "F=mg", "F=kx",
                  r"v=\sqrt{2gh}", r"T=2\pi\sqrt{\dfrac{m}{k}}", "Q=CV", "V=IR", "F=qvB",
                  r"v=f\lambda", r"E=hf", r"pV=nRT", r"\Delta U=nR\Delta T",
                  r"\mu_0\varepsilon_0 c^2=1", r"v^2-0^2=2ax", "F=Z", "Z=mg",
                  r"2nd=m\lambda", r"d\sin\theta=m\lambda", r"x=\dfrac{mL\lambda}{d}",
                  r"\dfrac{r^2}{R}=m\lambda", r"B=\mu_0 n I", "M=Fl",
                  r"\dfrac{1}{\lambda}=R\left(\dfrac{1}{2^2}-\dfrac{1}{n^2}\right)"):
            self.assertFalse(self.bad(f), f)
        # 空白入り整数列挙・整数宣言でも誤検知しない（P1-3）
        for extra in (r"$2nd=m\lambda$（$m=1,\ 2,\ \dots$）", r"$m$ は整数とする。$2nd=m\lambda$ である。"):
            self.assertNotIn("symbol-dimension", findings(extra, "physics", dimensions=True), extra)

    def test_ambiguous_is_warn_confirmed_is_error(self):
        # 多義文字の意味が問題文や --dim で確定していない不一致は WARN，すべて確定している不一致は ERROR（P1-3）
        self.assertEqual(findings("$F=mv^2$", "physics", dimensions=True).get("symbol-dimension"), "WARN")
        self.assertEqual(
            findings("$F=mv^2$", "physics", problem="質量 $m$ の物体に力 $F$ がはたらき，速さ $v$ で動く。", dimensions=True).get("symbol-dimension"),
            "ERROR",
        )
        dims = list(map(hs._dim_arg, ("u=m", "a=m/s^2", "t=s")))
        self.assertEqual(findings("$u=at$", "physics", dimensions=True, dim=dims).get("symbol-dimension"), "ERROR")

    def test_trig_and_wave(self):
        self.assertFalse(self.bad(r"F=mg\sin\theta"))
        self.assertTrue(self.bad(r"F=mg\cos\theta+mv^2"))
        self.assertFalse(self.bad(r"x=L\cos(\omega t)"))
        self.assertTrue(self.bad(r"x=L\cos(t)", "時間 $t$"))
        self.assertFalse(self.bad(r"u=f\lambda", None, "u=m/s", "f=1/s"))
        self.assertTrue(self.bad(r"u=f\lambda", None, "u=m", "f=1/s", r"\lambda=m"))

    def test_wrong(self):
        for f in ("mg+mv^2", "F=mg-mv^2", "v=v_0+a", r"F=mv^2", r"v=\sqrt{2g}",
                  r"V=IRt", r"v=f/\lambda", r"F=ma=mv", r"Z=mg+mv^2"):
            self.assertTrue(self.bad(f), f)
        self.assertNotIn("symbol-dimension", findings("$F=mg+mv^2$", "physics"))
        self.assertNotIn("symbol-dimension", findings("$F=mv^2$ は誤り。", "physics", dimensions=True))

    def test_meaning(self):
        # CV² はエネルギー。Q の意味が電気量と決まったときだけ不一致。
        self.assertFalse(self.bad("Q=CV^2"))
        self.assertTrue(self.bad("Q=CV^2", "電気量 $Q$，電気容量 $C$，電圧 $V$"))
        self.assertTrue(self.bad("E=qV", "電場の強さを $E$ とする。"))
        self.assertFalse(self.bad("E=qV", "電場の強さを $E$ とする。", "E=J"))
        self.assertTrue(self.bad("u=at", None, "u=m"))
        self.assertFalse(self.bad("u=at", None, "u=m/s"))
        self.assertTrue(self.bad("T=t", "絶対温度 $T$，時間 $t$"))
        self.assertFalse(self.bad("T=t", "周期 $T$"))
        self.assertTrue(self.bad(r"\mu_0=I", None, r"\mu_0=H/m"))
        self.assertTrue(self.bad(r"\varepsilon_0=I", None, r"\varepsilon_0=F/m"))
        self.assertTrue(self.bad(r"pV=nRTt", "圧力 $p$，体積 $V$，気体定数 $R$，絶対温度 $T$，物質量 $n$"))
        text = r"$r=\dfrac{m}{M}$ とおく。$F=rmg$ である。"
        self.assertNotIn("symbol-dimension", findings(text, "physics", dimensions=True))
        self.assertIn("symbol-dimension", findings(text.replace("rmg", "rm"), "physics", dimensions=True))
        # 関数記法 Q(V) と積 p(V-V_0) の両立（関数・積の両解釈で矛盾するときだけ指摘）
        thermo_ok = (r"$Q(V)=\dfrac{2p_0}{V_0}(V-V_0)(4V_0-V)$ より，"
                     r"$Q\left(\dfrac{5}{2}V_0\right)=\dfrac{9}{2}p_0V_0$，$Q(3V_0)=4p_0V_0$ である。")
        self.assertNotIn("symbol-dimension", findings(thermo_ok, "physics", dimensions=True))
        thermo_bad = r"$Q(V)=\dfrac{3}{2}p_0$ である。"
        self.assertIn("symbol-dimension", findings(thermo_bad, "physics", dimensions=True))
        mixed_ok = r"$p(V)=p_0\dfrac{V_0}{V}$，$W=p(V-V_0)$，$W=p(3V_0)$ である。"
        self.assertNotIn("symbol-dimension", findings(mixed_ok, "physics", dimensions=True))
        mixed_bad = r"$p(V)=p_0\dfrac{V_0}{V}$，$F=p(V-V_0)$ である。"
        self.assertIn("symbol-dimension", findings(mixed_bad, "physics", dimensions=True))
        self.assertNotIn("symbol-dimension", findings(r"$x(t)=A\sin\omega t$，$x(t+T)=x(t)$ である。", "physics", dimensions=True))
        self.assertNotIn("symbol-dimension", findings(r"$v(t+\Delta t)-v(t)=a\Delta t$ である。", "physics", dimensions=True))
        self.assertIn("symbol-dimension", findings(r"$v(t)=gt^{2}$ である。", "physics", dimensions=True))

    def test_invalid_options(self):
        for item in ("x=garbage", "x=m/", "x=", "1=m", "x=(m", "u=m//s"):
            with self.assertRaises(hs.argparse.ArgumentTypeError):
                hs._dim_arg(item)
        with self.assertRaises(ValueError):
            findings(BODY, dimensions=True)
        with self.assertRaises(ValueError):
            findings(BODY, mode="standard", fmt="other")
