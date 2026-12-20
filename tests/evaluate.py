"""評価セット（tests/evalset/）で hs_check.py の誤検出と見逃しを数える。

    python3 -B tests/evaluate.py                        今の検査の表を出す
    python3 -B tests/evaluate.py --script old.py        別の版の検査を同じ評価セットで測る
    python3 -B tests/evaluate.py --write-baseline       今の数を tests/evalset/baseline.json に書く

誤検出：正しい答案に出た ERROR・WARN。規則ごとに，出た答案の本数を数える。
見逃し：誤りを入れた答案のうち，期待した規則がどれも出なかったもの。誤りの種類ごとに数える。
別の版は規則の名前が違うので，書式以外の ERROR・WARN が1つでも出れば「見つけた」と数える（別の版に有利な数え方）。
"""
import argparse
import collections
import glob
import importlib.util
import json
import os
import random
import re
import sys

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
EVALSET = os.path.join(HERE, "evalset")
BASELINE = os.path.join(EVALSET, "baseline.json")
SCRIPT = os.path.join(os.path.dirname(HERE), "skills", "high-school-math-answers", "scripts", "hs_check.py")
# 別の版を測るとき，書式の指摘とみなして「見つけた」に数えない規則
FORM = {"answer-missing", "kaitou-missing", "frac", "touten", "desu-masu", "paren-delim", "displaystyle", "ineq", "bullet",
        "eqno-format", "eqno-display-mix", "sections", "answer-inline", "after-answer", "text-unit", "circled-in-math"}
CALC = {"calc", "calc-rounded", "calc-scale", "unit-equation", "algebra"}

Item = collections.namedtuple("Item", "name subject topic expect problem body")


def load_checker(path=SCRIPT):
    spec = importlib.util.spec_from_file_location("hs_check_eval", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def load_set(name):
    """「### 名前 | 科目 | 分野（誤りの種類） | 期待する規則」で区切ったファイルを読む。"""
    items = []
    for part in re.split(r"(?m)^### ", _read(os.path.join(EVALSET, name)))[1:]:
        head, body = part.split("\n", 1)
        fields = [x.strip() for x in head.split("|")] + [""]
        m = re.match(r"問題：(.*)\n", body)
        items.append(Item(fields[0], fields[1], fields[2], set(filter(None, fields[3].split(","))),
                          m.group(1) if m else None, body[m.end():] if m else body))
    return items


def load_answers():
    """モデルが書いた答案32本。採点者2人が，最終の答はどれも正しいとしたもの。問6・7が物理。"""
    parts = re.split(r"(?m)^## 問(\d+).*$", _read(os.path.join(EVALSET, "answers", "problems.md")))
    problems = dict(zip(parts[1::2], parts[2::2]))
    items = []
    for path in sorted(glob.glob(os.path.join(EVALSET, "answers", "*-*.md"))):
        name = os.path.splitext(os.path.basename(path))[0]
        number = name.split("-")[1]
        items.append(Item(name, "physics" if number in "67" else "math", "モデルの答案", set(), problems[number], _read(path)))
    return items


def load_lines():
    items = []
    for subject, block in re.findall(r"(?ms)^## (\w+)\n(.*?)(?=^## |\Z)", _read(os.path.join(EVALSET, "correct-lines.md"))):
        for i, line in enumerate(filter(None, block.split("\n")), 1):
            items.append(Item("{}-{}".format(subject, i), subject, "式の一覧", set(), None, "**解答**\n\n" + line + "\n"))
    return items


def correct_items():
    names = sorted(os.path.basename(p) for p in glob.glob(os.path.join(EVALSET, "correct-?.md")))
    return load_answers() + [x for n in names for x in load_set(n)] + load_lines()


def wrong_items():
    names = sorted(os.path.basename(p) for p in glob.glob(os.path.join(EVALSET, "wrong-*.md")))
    return [x for n in names for x in load_set(n)]


def mutants(seed=1):
    """正しい式の右辺の数を1つ変えた式。乱数の種を決めているので毎回同じ。"""
    rng = random.Random(seed)
    out = []
    for item in load_lines():
        for seg in re.findall(r"\$[^$]+\$", item.body):
            if seg.count("=") != 1 or re.search(r"[a-zA-Z]=|:|equiv|lim", seg):
                continue
            left, right = seg.split("=")
            spots = list(re.finditer(r"(?<![\d.^_{])\d+(?:\.\d+)?(?![\d.])", right))
            if not spots:
                continue
            m = rng.choice(spots)
            v = m.group()
            new = "{:.{}f}".format(float(v) * 1.5 + 1, len(v.split(".")[1])) if "." in v else str(int(v) + 3)
            bad = left + "=" + right[:m.start()] + new + right[m.end():]
            out.append(Item(bad, item.subject, "数を1つ変えた式", CALC, None, "**解答**\n\n" + bad + "\n"))
    return out


def measure(hs, other=False):
    """{"false": {段階: {規則: 本数}}, "missed": {種類: [見逃し, 全部]}, "details": […]}"""
    false = {"ERROR": collections.Counter(), "WARN": collections.Counter()}
    touched, details = collections.Counter(), []
    good = correct_items()
    for item in good:
        found = {(f["level"], f["id"]) for f in hs.lint_text(item.body, item.subject, item.problem)}
        for level in false:
            hit = sorted(rid for lv, rid in found if lv == level)
            false[level].update(hit)
            touched[level] += bool(hit)
            details += ["誤検出 {} {} [{}]".format(item.name, level, rid) for rid in hit]
    missed = {}
    for item in wrong_items() + mutants():
        found = {f["id"] for f in hs.lint_text(item.body, item.subject, item.problem) if f["level"] in false}
        ok = bool(found - FORM) if other else bool(found & item.expect)
        row = missed.setdefault(item.topic, [0, 0])
        row[0] += not ok
        row[1] += 1
        if not ok:
            details.append("見逃し {}（{}）出た規則：{}".format(item.name, item.topic, "，".join(sorted(found)) or "なし"))
    return {"correct": len(good), "touched": dict(touched), "false": {k: dict(sorted(v.items())) for k, v in false.items()},
            "missed": missed, "details": details}


def report(result):
    n = result["correct"]
    out = ["正しい答案 {} 本".format(n)]
    for level in ("ERROR", "WARN"):
        hit = result["touched"].get(level, 0)
        out.append("  {} が出た答案 {} 本（{:.1f}%）".format(level, hit, 100 * hit / n))
        out += ["    {:<22} {:>3} 本（{:.1f}%）".format(rid, c, 100 * c / n)
                for rid, c in sorted(result["false"][level].items(), key=lambda x: -x[1])]
    rows = {k: v for k, v in result["missed"].items() if k != "数を1つ変えた式"}
    miss, total = (sum(v[i] for v in rows.values()) for i in (0, 1))
    out.append("誤りを入れた答案 {} 本，見逃し {} 本（{:.1f}%。規則を直すのに使った答案での数で，初めて見る答案ではもっと見逃す）".format(total, miss, 100 * miss / total))
    out += ["    {} {} / {}".format(k, *v) for k, v in rows.items()]
    out.append("数を1つ変えた式 {1} 個，見逃し {0} 個".format(*result["missed"]["数を1つ変えた式"]))
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description="評価セットで hs_check.py を測る")
    parser.add_argument("--script", help="測る hs_check.py（既定はこのリポジトリのもの）")
    parser.add_argument("--details", action="store_true", help="1件ずつ出す")
    parser.add_argument("--write-baseline", action="store_true", help="今の数を baseline.json に書く")
    args = parser.parse_args()
    result = measure(load_checker(args.script or SCRIPT), other=bool(args.script))
    print(report(result))
    if args.details:
        print("\n".join(result["details"]))
    if args.write_baseline:
        if args.script:
            parser.error("--write-baseline は，このリポジトリの検査だけに使う")
        with open(BASELINE, "w", encoding="utf-8") as handle:
            json.dump({"false": result["false"], "missed": result["missed"]}, handle, ensure_ascii=False, indent=1, sort_keys=True)
            handle.write("\n")


if __name__ == "__main__":
    main()
