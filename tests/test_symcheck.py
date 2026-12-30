"""uv run --with sympy python -B -m unittest discover -s tests -p test_symcheck.py"""
import importlib.util
import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATH = ROOT / "skills/high-school-math-answers/scripts/hs_symcheck.py"
PHYS = ROOT / "skills/high-school-physics-answers/scripts/hs_symcheck.py"
AVAILABLE = importlib.util.find_spec("sympy") is not None


class TestDistribution(unittest.TestCase):
    def test_both_skills_standalone(self):
        self.assertEqual(MATH.read_bytes(), PHYS.read_bytes())


@unittest.skipUnless(AVAILABLE, "optional SymPy")
class TestSymcheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("hs_symcheck", MATH)
        cls.helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.helper)

    def verify(self, status, *args):
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            actual = self.helper.main(args)
        self.assertEqual(actual, status, log.getvalue())
        return log.getvalue()

    def test_identity(self):
        self.verify(0, "identity", "(x+y)^2", "x**2+2*x*y+y^2")
        self.verify(1, "identity", "sqrt(x^2)", "x")
        self.verify(1, "identity", "sqrt(x)", "x")
        self.verify(0, "identity", "sqrt(x^2)", "x", "--positive", "x")
        self.verify(0, "identity", "0.1+0.2", "3/10")
        # 絶対値を含む恒等式は不一致（1）にせず保留（2）にする。--positive x があれば一致（0）（R2）
        self.verify(2, "identity", "log(x^2)", "2*log(Abs(x))")
        self.verify(0, "identity", "log(x^2)", "2*log(Abs(x))", "--positive", "x")

    def test_differentiation(self):
        self.verify(0, "diff", "t*sin(t)", "sin(t)+t*cos(t)", "--var", "t")
        self.verify(0, "diff", "cos(x)", "-sin(x)")
        self.verify(0, "diff", "1/x", "-1/x^2")
        self.verify(2, "diff", "log(Abs(x))", "1/x")
        self.verify(0, "diff", "log(Abs(x))", "1/x", "--positive", "x")
        self.verify(1, "diff", "x^3", "2*x^2")

    def test_integrals(self):
        self.verify(0, "primitive", "cos(x)", "sin(x)+C")
        self.verify(2, "primitive", "1/x", "log(Abs(x))+C")
        self.verify(0, "primitive", "1/x", "log(Abs(x))+C", "--positive", "x")
        self.verify(1, "primitive", "2*x", "x^3+C")
        self.verify(0, "integral", "x^2", "8/3", "--bounds", "0", "2")
        self.verify(1, "integral", "x^2", "0", "--bounds", "0", "2")

    def test_sequence(self):
        params = ("--first", "1", "--next", "a+2*n+1")
        self.assertIn("n=3 OK", self.verify(0, "terms", "n^2", *params))
        self.assertIn("n=3 DIFF", self.verify(1, "terms", "n^2+(n-1)*(n-2)", *params))
        self.verify(1, "terms", "n^2", "--first", "2", "--next", "a+2*n+1")

    def test_limit_and_value(self):
        self.verify(0, "limit", "sin(x)/x", "1", "--at", "0")
        self.verify(1, "limit", "Abs(x)/x", "1", "--at", "0")
        self.verify(0, "limit", "Abs(x)/x", "1", "--at", "0", "--side", "+")
        self.verify(0, "limit", "Abs(x)/x", "-1", "--at", "0", "--side", "-")
        self.verify(0, "limit", "m*v/(m+M)", "0", "--var", "M", "--at", "oo")
        self.verify(0, "value", "m*v/(m+M)", "v/2", "--set", "M=m")
        self.verify(0, "value", "x+y", "5", "--set", "x=2", "--set", "y=3")
        self.verify(2, "value", "1/x", "1", "--set", "x=0")
        self.verify(2, "value", "x", "1", "--set", "t=0")
        self.verify(2, "limit", "sin(1/x)", "0", "--at", "0")

    def test_no_code_or_silent_unknowns(self):
        for expr in ("__import__('os')", "x.__class__", "sin.__call__(x)", "abc(x)", "f[0]",
                     "x+", "2**10000000", "((1.5^1000)^1000)^1000", "((2^100)^100)^100",
                     "x"*400, "True", "1/0"):
            self.verify(2, "identity", expr, "1")
