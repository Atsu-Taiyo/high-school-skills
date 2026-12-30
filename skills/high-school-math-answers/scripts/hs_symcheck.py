#!/usr/bin/env python3
"""答案の外で使う任意の検算。uv run --with sympy hs_symcheck.py --help

変数は実数。積は *，累乗は ** または ^，分数は 1/2。π は pi，無限大は oo。
検算用に自分で転記した短い式専用。定義域・仮定や積分区間内の特異点は別に確認する。
恒等式は共通の定義域で式の差を調べる。有限個の値の一致は一般項の証明にはならない。
"""
import argparse
import ast
import operator
import re
import sys

try:
    import sympy as sp
except ImportError:
    sys.exit("SymPy が必要です。uv run --with sympy hs_symcheck.py --help")

FUNCTIONS = {name: getattr(sp, name) for name in ("sin", "cos", "tan", "exp", "sqrt", "log", "Abs")}
CONSTANTS = {"pi": sp.pi, "oo": sp.oo}
BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def variable(name, positive):
    if name in FUNCTIONS or name in CONSTANTS or not re.fullmatch(r"[a-zA-Z][a-zA-Z_0-9]*", name):
        raise ValueError("変数名を確認: " + name)
    return sp.Symbol(name, positive=True) if name in positive else sp.Symbol(name, real=True)


def _check_rational_size(value):
    if value.is_Rational:
        bits = max(abs(int(value.p)).bit_length(), abs(int(value.q)).bit_length())
        if bits > 4000:
            raise ValueError("数が大きすぎる")
    return value


def expression(source, positive=()):
    """文字列を SymPy に渡さない。許可した AST の節から式を組み立てる。"""
    if len(source) > 300 or not re.fullmatch(r"[a-zA-Z0-9_ +*/^().-]+", source):
        raise ValueError("式の長さまたは文字を確認")
    source = source.strip().replace("^", "**")
    tree = ast.parse(source, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 120:
        raise ValueError("式が長すぎる")

    def read(node):
        if isinstance(node, ast.Name):
            if node.id in CONSTANTS:
                return CONSTANTS[node.id]
            return variable(node.id, positive)
        if isinstance(node, ast.Constant):
            raw = ast.get_source_segment(source, node)
            if re.fullmatch(r"\d+(?:\.\d+)?", raw):
                return _check_rational_size(sp.Rational(raw))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return -read(node.operand) if isinstance(node.op, ast.USub) else read(node.operand)
        if isinstance(node, ast.BinOp):
            a, b = read(node.left), read(node.right)
            if type(node.op) in BINARY:
                return _check_rational_size(BINARY[type(node.op)](a, b))
            if isinstance(node.op, ast.Pow):
                if b.is_number and (not b.is_finite or abs(b) > 1000):
                    raise ValueError("指数が大きすぎる")
                if a.is_Rational and b.is_Integer:
                    bits = max(abs(int(a.p)).bit_length(), abs(int(a.q)).bit_length())
                    if abs(int(b)) * bits > 4000:
                        raise ValueError("数が大きすぎる")
                elif a.is_Rational and b.is_Rational:
                    bits = max(abs(int(a.p)).bit_length(), abs(int(a.q)).bit_length())
                    if abs(int(b.p)) * bits > 4000 or abs(int(b.q)) > 100:
                        raise ValueError("数が大きすぎる")
                return _check_rational_size(a ** b)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in FUNCTIONS and len(node.args) == 1 and not node.keywords):
            return FUNCTIONS[node.func.id](read(node.args[0]))
        raise ValueError("未対応の式です。積は *，関数は sin(x) などと書きます")

    result = read(tree.body)
    if result.has(sp.zoo, sp.nan):
        raise ValueError("未定義")
    return result


def compare(actual, expected):
    """固定した点で不一致の実例を先に探し，判定が乱数の標本に左右されないようにする。"""
    gap = sp.simplify(actual - expected)
    if gap == 0:
        return True
    names = sorted(gap.free_symbols, key=str)
    for shift in range(4):
        point = {x: sp.Rational(7 * (i + 1) + 3 * shift, 5) * (1 if x.is_positive or shift % 2 else -1)
                 for i, x in enumerate(names)}
        value = gap.subs(point).evalf(30)
        if value.is_real and value.is_finite and abs(value) > sp.Float("1e-15"):
            return False
    # equals は絶対値を含む正しい等式にも False を返す（1/x と log(Abs(x)) の導関数など）。実例がなければ保留にする。
    return True if gap.equals(0) else None


def check(args):
    def parse(s):
        return expression(s, args.positive)

    def var(s):
        return variable(s, args.positive)

    for name in args.positive:
        var(name)
    f = parse(args.expr)
    if args.action == "terms":
        n, a = var("n"), var("a")
        if a in f.free_symbols or n in parse(args.first).free_symbols:
            raise ValueError("一般項には n，漸化式には a と n，初項には定数を使う")
        value, step = parse(args.first), parse(args.next)
        for i in (1, 2, 3):
            yield "n=" + str(i), f.subs(n, i), value
            value = step.subs({n: i, a: value}, simultaneous=True)
        return
    expected = parse(args.expected)
    x = var(args.var)
    if args.action == "diff":
        f = sp.diff(f, x)
    elif args.action == "primitive":
        # 積分定数の違いは許す。
        f, expected = sp.diff(expected, x), f
    elif args.action == "integral":
        lo, hi = map(parse, args.bounds)
        if x in lo.free_symbols | hi.free_symbols:
            raise ValueError("積分端に積分変数が含まれる")
        f = sp.integrate(f, (x, lo, hi))
    elif args.action == "limit":
        point = parse(args.at)
        if x in point.free_symbols:
            raise ValueError("極限点に変数が含まれる")
        sides = ["+", "-"] if args.side == "both" and point.is_finite else [args.side]
        for side in sides:
            yield "limit " + side, sp.limit(f, x, point, dir="+" if side == "both" else side), expected
        return
    elif args.action == "value":
        substitutions = {}
        for pair in args.set:
            name, _, raw = pair.partition("=")
            if var(name) not in f.free_symbols or var(name) in substitutions:
                raise ValueError("変数がないか重複: " + name)
            substitutions[var(name)] = parse(raw)
        f = f.subs(substitutions, simultaneous=True)
    yield args.action, f, expected


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog="終了値 0 一致 / 1 不一致 / 2 入力エラー・判定保留")
    sub = parser.add_subparsers(dest="action", required=True)
    for key, desc in (("identity", "恒等式の左辺と右辺"), ("diff", "元の式と導関数"),
                      ("primitive", "被積分関数と原始関数"), ("integral", "被積分関数と定積分の値"),
                      ("terms", "一般項と漸化式を初項から3項照合"),
                      ("limit", "数学・物理の極限値"), ("value", "境界値などの代入")):
        p = sub.add_parser(key, help=desc, description=desc)
        p.add_argument("expr")
        p.add_argument("--positive", action="append", default=[], metavar="NAME", help="正の変数（複数回可）")
        if key == "terms":
            p.add_argument("--first", required=True)
            p.add_argument("--next", required=True, help="a は現在の項，n は現在の番号。例 2*a+n")
            continue
        p.add_argument("expected")
        p.add_argument("--var", default="x")
        if key == "integral":
            p.add_argument("--bounds", nargs=2, required=True, metavar=("LOW", "HIGH"))
        if key == "limit":
            p.add_argument("--at", required=True)
            p.add_argument("--side", choices=("both", "+", "-"), default="both")
        if key == "value":
            p.add_argument("--set", action="append", required=True, metavar="NAME=VALUE")
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # 負号で始まる数式引数（-sin(x), -1/x^2 など）をオプションと誤認させない。単独の -（--side -）は除外する。
    norm_argv = [(" " + tok) if tok.startswith("-") and tok not in ("-", "-h") and not tok.startswith("--") else tok
                 for tok in raw_argv]
    args = parser.parse_args(norm_argv)
    status = 0
    try:
        for label, actual, expected in check(args):
            if any(z.has(sp.zoo, sp.nan, sp.Integral, sp.Limit, sp.AccumBounds) for z in (actual, expected)):
                raise ValueError("未定義または未評価")
            if actual == expected:
                match = True
            elif actual in (sp.oo, -sp.oo) or expected in (sp.oo, -sp.oo):
                match = False
            else:
                match = compare(actual, expected)
            code = 2 if match is None else int(not match)
            print(label, ("OK", "DIFF", "UNKNOWN")[code], actual, "/", expected)
            status = max(status, code)
    except (SyntaxError, ValueError, TypeError, ArithmeticError, NotImplementedError, RecursionError) as exc:
        print("UNKNOWN", exc, file=sys.stderr)
        return 2
    return status


if __name__ == "__main__":
    sys.exit(main())
