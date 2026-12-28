"""The sums of a written solution are worked out again."""

import pytest

from app.ai.arithmetic import mistakes
from app.ai.plain_math import is_messy, readable


@pytest.mark.parametrize(
    "line",
    [
        "(d1)^T Q d1 = (1632 + 2176) / 2401 = 3808 / 2401 = 16 / 49",
        "f(1.52788) = (1.52788)^3 - 6*(1.52788)^2 + 9*(1.52788) + 6 = 12.382",
        "- f(3.0558) = 3.0558^3 \u2212 6(3.0558)^2 + 9(3.0558) + 6 \u2248 7.371 (larger)",
        "**x** = 2 + 3\u00b2 = 12",
        "x_3 = 5 - (73.4132 * (5 - 2)) / (73.4132 - (-4.6109)) = 3.1773",
        "e^2 - 3(2)^2 = 4.6109",
    ],
)
def test_a_wrong_sum_is_found(line):
    assert len(mistakes(line)) == 1, line


@pytest.mark.parametrize(
    "line",
    [
        "x_3 = 5 - (73.4132 * (5 - 2)) / (73.4132 - (-4.6109)) = 5 - (220.2396 / 78.0241) = 5 - 2.8227 = 2.1773",
        "f(1.52788) = 3.566 - 14.001 + 13.751 + 6 = 9.317",
        "e^2 - 3(2)^2 = 7.3891 - 12 = -4.6109",
        "alpha_0 = -(-8) / 112 = 8 / 112 = 1 / 14",
        "x = 3, y = 4 and z = 5",
        "A + 1 = 1 and 1 + 1 = 1",
        "1101 = 13",
        "7 + 5 = 2 (mod 10)",
        "for (i = 0; i <= 3; i++) x == 4 - 1",
        "B = B + 1",
        "- 3 + 4 = 7",
        "sqrt(16) + 1 = 5.",
        "| 3 + 4 | = 9 |",
        "x1 = 4 - 0.61803*(4 - 0) = 1.5279",
        "9**9**9**9 = 3",
        "2 / 0 = 5",
        "R(A, B, C, D) with A -> B = 3",
    ],
)
def test_right_sums_and_other_text_pass(line):
    assert mistakes(line) == [], line


@pytest.mark.parametrize(
    ("latex", "plain"),
    [
        (r"\(x^{(1)} = \frac{8}{112} = \frac{1}{14} \approx 0.0714\)", "x^((1)) = (8/112) = (1/14) \u2248 0.0714"),
        (r"$\sqrt{x_{1}^{2} + 3} \le 5 \cdot \lambda$", "sqrt(x_1^2 + 3) <= 5 * \u03bb"),
        (r"\boxed{x_{\min}= (0.88,\;0.82)}", "x_min= (0.88, 0.82)"),
        (r"A = \begin{bmatrix} 14 & 2 \\ 2 & 10 \end{bmatrix}", "A = [14 2; 2 10]"),
        ("nothing to change", "nothing to change"),
    ],
)
def test_latex_becomes_text(latex, plain):
    assert readable(latex) == plain
    assert not is_messy(plain)
    assert readable(r"`a\frac{1}{2}` $x$") == r"`a\frac{1}{2}` x"


def test_latex_sums_are_checked_and_messy_drafts_noticed():
    assert mistakes(readable(r"\(\frac{3808}{2401} = \frac{16}{49}\)"))
    assert not mistakes(readable(r"\(\frac{8}{112} = \frac{1}{14}\)"))
    assert is_messy("f(1) = 12 (Wait, let me check)") and is_messy(r"\overbrace{x}")
    assert not is_messy("The transaction has to wait for the lock.") and not is_messy("```\n\\d+ wait, \n```")


def test_steps_in_a_table_become_a_list():
    table = (
        "Design\n\n| Step | Description |\n|---|---|\n| 1. | Use two stages. |\n"
        "| 2. | Connect: <br>\u2022 M0: I0, I1 <br>\u2022 M1: I2, I3 |\n\nDone."
    )
    assert readable(table) == ("Design\n\n1. Use two stages.\n2. Connect:\n   - M0: I0, I1\n   - M1: I2, I3\n\nDone.")
    truth = "| A | B |\n|---|---|\n| 0 | 1<br>0 |"
    assert readable(truth) == "| A | B |\n|---|---|\n| 0 | 1; 0 |"
    assert readable("one<br>two") == "one\ntwo"
    assert readable("```\na<br>b\n```") == "```\na<br>b\n```"
    trace = "| Step | Queue |\n|---|---|\n| start | A |\n"
    assert readable(trace) == trace


def test_a_drawing_in_one_line_is_refused():
    assert is_messy("| 1 | `+--+\\n|M0|\\n+--+\\n` |")
    assert not is_messy('```\nprintf("a\\n b\\n c\\n");\n```')
