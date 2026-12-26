"""Recalculates the sums in a written solution. Language models make slips in arithmetic that look convincing."""

import ast
import math
import re
from dataclasses import dataclass

MOST_SHOWN = 6
_SAME = str.maketrans(
    {"\u2212": "-", "\u2013": "-", "\u2011": "-", "\u00d7": "*", "\u00b7": "*", "\u22c5": "*", "\u00f7": "/"}
)
_POWERS = str.maketrans("\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079", "0123456789")
_EQUALS = re.compile(r"(?<![<>!=:+\-*/])=(?!=)|\u2248|\bapprox(?:\.|imately)?\b")
_LEADING = re.compile(r"\s*(-?\d+(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)?)(?=\s*(?:$|[;)]|\.(?:\s|$)|[A-Za-z(]))")
# A remainder, a power of ten written with e, a percentage or an angle has rules of its own.
_OTHER_RULES = re.compile(r"\bmod\b|%|\b(?:sin|cos|tan|log|deg|binary|hex|octal|base)", re.IGNORECASE)
_NAMES = {"e": math.e, "pi": math.pi}


@dataclass
class Value:
    """A number and how far off it may be, because printed decimals are rounded."""

    number: float
    error: float = 0.0


def _work_out(node: ast.AST, source: str) -> Value:
    if isinstance(node, ast.Expression):
        return _work_out(node.body, source)
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        decimals = (ast.get_source_segment(source, node) or "").partition(".")[2]
        return Value(float(node.value), 0.5 * 10 ** -len(decimals) if decimals else 0.0)
    if isinstance(node, ast.Name) and node.id in _NAMES:
        return Value(_NAMES[node.id])
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
        inner = _work_out(node.operand, source)
        return Value(-inner.number if isinstance(node.op, ast.USub) else inner.number, inner.error)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and len(node.args) == 1:
        inner = _work_out(node.args[0], source)
        if node.func.id == "sqrt" and inner.number > 0:
            root = math.sqrt(inner.number)
            return Value(root, inner.error / (2 * root))
        if node.func.id == "exp" and abs(inner.number) < 50:
            return Value(math.exp(inner.number), math.exp(inner.number) * inner.error)
        if node.func.id == "ln" and inner.number > 0:
            return Value(math.log(inner.number), inner.error / inner.number)
    if isinstance(node, ast.BinOp):
        left, right = _work_out(node.left, source), _work_out(node.right, source)
        a, b = left.number, right.number
        if isinstance(node.op, ast.Add):
            return Value(a + b, left.error + right.error)
        if isinstance(node.op, ast.Sub):
            return Value(a - b, left.error + right.error)
        if isinstance(node.op, ast.Mult):
            return Value(a * b, abs(a) * right.error + abs(b) * left.error)
        if isinstance(node.op, ast.Div):
            return Value(a / b, (left.error + abs(a / b) * right.error) / abs(b))
        if isinstance(node.op, ast.Pow) and abs(b) <= 20 and abs(a) < 1e6:
            power = a**b
            if isinstance(power, complex):
                raise ValueError("no real number")
            slope = abs(b * power / a) * left.error if a else 0.0
            return Value(power, slope + (abs(power * math.log(a)) * right.error if a > 0 else 0.0))
    raise ValueError("not a sum")


def _value(text: str) -> tuple[Value, bool] | None:
    """The value of a piece that is nothing but numbers, and whether it holds a sum."""
    text = text.strip().rstrip(".;:").strip()
    if not text or len(text) > 300:
        return None
    python = re.sub(r"(?<=[\d)])\s*(?=\()", "*", text.replace("[", "(").replace("]", ")").replace("^", "**"))
    try:
        return _work_out(ast.parse(python, mode="eval"), python), bool(re.search(r"[\d)]\s*[-+*/^(]", text))
    except (SyntaxError, ValueError, ArithmeticError, RecursionError, MemoryError):
        return None


def _agree(one: Value, two: Value) -> bool:
    slack = 2 * (one.error + two.error) + 0.004 * max(abs(one.number), abs(two.number))
    return abs(one.number - two.number) <= slack + 1e-9


def _plain(line: str) -> str:
    line = re.sub(
        "[\u2070\u00b9\u00b2\u00b3\u2074-\u2079]+",
        lambda found: "^" + found[0].translate(_POWERS),
        line.translate(_SAME),
    )
    line = re.sub(r"\*\*(?=\S)|(?<=\S)\*\*|`", "", line)
    line = re.sub(r"^\s*(?:[-*\u2022>]|\d+[.)])\s+", "", line)
    return re.sub(r"(?<=\d),(?=\d{3}\b)", "", line)


def mistakes(text: str) -> list[str]:
    """The lines whose numbers do not add up, each with the right value."""
    found: list[str] = []
    for line in text.splitlines():
        if _OTHER_RULES.search(line) or line.lstrip().startswith("|"):
            continue
        for part in re.split(r"[,;:]\s+|\s(?:and|so|=>|->)\s|[\u21d2\u2192]", _plain(line)):
            numbers = re.findall(r"\d+(?:\.\d+)?", part)
            if all(set(number) <= {"0", "1"} for number in numbers):
                continue  # Logic and binary numbers: 1 + 1 = 1.
            pieces = _EQUALS.split(part)
            values = [_value(piece) for piece in pieces]
            if len(pieces) > 1 and values[-1] is None and (start := _LEADING.match(pieces[-1])):
                values[-1] = _value(start[1])
            for index in range(len(pieces) - 1):
                left, right = values[index], values[index + 1]
                if left is None or right is None or not (left[1] or right[1]) or _agree(left[0], right[0]):
                    continue
                said = f"{pieces[index].strip()} = {pieces[index + 1].strip()}"
                found.append(
                    f"{said[:160]} (the left side is {left[0].number:.6g}, the right side {right[0].number:.6g})"
                )
    return list(dict.fromkeys(found))
