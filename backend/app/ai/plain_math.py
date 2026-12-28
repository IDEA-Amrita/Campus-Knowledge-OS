"""Formulas as plain text. Models write LaTeX although they are asked not to, and the chat does not draw it."""

import re

_SIGNS = {
    "times": "*", "cdot": "*", "div": "/", "approx": "\u2248", "leq": "<=", "le": "<=", "geq": ">=", "ge": ">=",
    "neq": "\u2260", "ne": "\u2260", "pm": "\xb1", "infty": "\u221e", "to": "->", "rightarrow": "->",
    "Rightarrow": "=>", "implies": "=>", "in": "\u2208", "nabla": "\u2207", "partial": "\u2202", "sum": "\u03a3",
    "int": "\u222b", "cdots": "...", "ldots": "...", "dots": "...", "oplus": "\u2295", "wedge": "\u2227",
    "vee": "\u2228", "cup": "\u222a", "cap": "\u2229", "alpha": "\u03b1", "beta": "\u03b2", "gamma": "\u03b3",
    "delta": "\u03b4", "Delta": "\u0394", "epsilon": "\u03b5", "varepsilon": "\u03b5", "lambda": "\u03bb",
    "mu": "\u03bc", "pi": "pi", "sigma": "\u03c3", "theta": "\u03b8", "phi": "\u03c6", "varphi": "\u03c6",
    "rho": "\u03c1", "tau": "\u03c4", "omega": "\u03c9", "Omega": "\u03a9", "eta": "\u03b7", "sin": "sin",
    "cos": "cos", "tan": "tan", "ln": "ln", "log": "log", "exp": "exp", "min": "min", "max": "max", "det": "det",
    "top": "T", "quad": " ", "qquad": "  ", "left": "", "right": "", "big": "", "Big": "", "bigl": "", "bigr": "",
    "displaystyle": "", "star": "*", "ast": "*", "circ": "\xb0", "bar": "", "vec": "", "hat": "",
}  # fmt: skip
_INNER = r"\{([^{}]*)\}"
_COMMAND = re.compile(r"\\([A-Za-z]+)")
_MATRIX = re.compile(r"\\begin\{[a-z]*matrix\}((?:(?!\\begin).)*?)\\end\{[a-z]*matrix\}", re.DOTALL)
_THINKING = re.compile(
    r"\bwait\b[,.:!]|\blet(?:'s| us| me) (?:re-?check|recalculate|re-?compute)|\bactually, ", re.IGNORECASE
)
_FENCED = re.compile(r"(```.*?```)", re.DOTALL)
_CODE = re.compile(r"(```.*?```|`[^`\n]*`)", re.DOTALL)


def _bracketed(text: str) -> str:
    text = text.strip()
    return text if re.fullmatch(r"[\w.\u0370-\u03ff]+", text) else f"({text})"


def _matrix(found: re.Match[str]) -> str:
    rows = [" ".join(cell.strip() for cell in row.split("&")) for row in found[1].split("\\\\") if row.strip()]
    return f"[{'; '.join(rows)}]"


def _plain(text: str) -> str:
    text = re.sub(r"\\[\[\]()]|\$\$?", "", text)
    text = re.sub(r"\\(?:text|mathrm|mathbf|mathit|operatorname|boxed|bm|boldsymbol|mathbb)\b(?=\{)", "\\\\keep", text)
    text = _COMMAND.sub(lambda found: _SIGNS.get(found[1], found[0]), text)
    for _ in range(8):  # From the inside out.
        before = text
        text = re.sub(
            r"\\begin\{[a-z]*matrix\}((?:(?!\\begin).)*?)\\end\{[a-z]*matrix\}", _matrix, text, flags=re.DOTALL
        )
        text = re.sub(rf"\\keep{_INNER}", r"\1", text)
        text = re.sub(rf"([\^_]){_INNER}", lambda found: found[1] + _bracketed(found[2]), text)
        text = re.sub(rf"\\sqrt\s*{_INNER}", r"sqrt(\1)", text)
        text = re.sub(rf"\\[dt]?frac\s*{_INNER}\s*{_INNER}", lambda f: f"({_bracketed(f[1])}/{_bracketed(f[2])})", text)
        if text == before:
            break
    text = re.sub(r"\\[,;:! ]", " ", text)
    return re.sub(r"\\([{}%_&#])", r"\1", text)


_BREAK = re.compile(r"\s*<br\s*/?>\s*", re.IGNORECASE)
_STEPS = re.compile(r"^\|\s*(?:step|no\.?|#)\s*\|[^|\n]*\|[ \t]*\n\|[\s:|-]+\|[ \t]*\n((?:\|.*(?:\n|$))+)", re.I | re.M)
_ROW = re.compile(r"\|\s*(?:step\s*)?\**(\d+)[.):]?\**\s*\|(.*)\|\s*", re.IGNORECASE)


def _steps(found: re.Match[str]) -> str:
    """A table of steps as a numbered list. Long sentences in narrow cells are hard to read."""
    lines = []
    for line in found[1].splitlines():
        row = _ROW.fullmatch(line)
        if row is None:
            return found[0]
        first, *more = [piece.lstrip("\u2022- ").strip() for piece in _BREAK.split(row[2]) if piece.strip()] or [""]
        lines += [f"{row[1]}. {first}", *(f"   - {piece}" for piece in more)]
    return "\n".join(lines) + "\n"


def _without_html(text: str) -> str:
    text = _STEPS.sub(_steps, text)
    return "\n".join(
        _BREAK.sub("; " if line.startswith("|") else "\n", line).replace("; \u2022 ", "; ") for line in text.split("\n")
    )


def readable(text: str) -> str:
    """Leaves code as it is."""
    text = "".join(part if part.startswith("```") else _without_html(part) for part in _FENCED.split(text))
    if "\\" not in text and "$" not in text:
        return text
    return "".join(part if part.startswith("`") else _plain(part) for part in _CODE.split(text))


def is_messy(text: str) -> bool:
    """Formulas that could not be turned into text, or a draft that argues with itself."""
    words = _CODE.sub("", text)
    if any(line.count("\\n") > 2 for line in _FENCED.sub("", text).splitlines()):
        return True  # A drawing squeezed into one line.
    return bool(_COMMAND.search(words) or _THINKING.search(words))
