"""Dice notation and the small expression language used by compiled system schemas (C7).

Both are parsed here and nowhere else, so the m2 engine evaluates exactly what the
validator accepted. Pure: no I/O.

Dice: ``NdM``, ``NdM+K``, ``NdM-K``, and a multiplier ``NdMxK`` (also ``*`` or ``×``), applied
before the modifier: ``2d10x10`` rolls 2d10 and multiplies by 10 (``d100`` means ``1d100``). Faces run 1..M unless the
schema marks the roll ``zero_based`` (0..M-1, as some systems read percentile dice).

Expressions: numbers, dotted names (``stats.strength``, ``vars.check.success``),
``+ - * /``, comparisons (``== != < <= > >=``), ``and or not``, parentheses and the
functions ``min max floor ceil abs``. Grammar is versioned with the schema
(``SCHEMA_VERSION`` in ``system_schema.py``); extend by adding tokens, not by changing
meaning.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

DICE_RE = re.compile(r"^\s*(\d*)d(\d+)\s*(?:[x*\u00d7]\s*(\d+))?\s*(?:([+-])\s*(\d+))?\s*$", re.IGNORECASE)
FUNCTIONS = frozenset({"min", "max", "floor", "ceil", "abs"})


class ExprError(ValueError):
    """A dice string or expression that does not parse."""


@dataclass(frozen=True)
class Dice:
    count: int
    sides: int
    modifier: int = 0
    multiplier: int = 1

    def value_range(self, zero_based: bool = False) -> tuple[int, int]:
        low_face = 0 if zero_based else 1
        high_face = self.sides - 1 if zero_based else self.sides
        return (
            self.count * low_face * self.multiplier + self.modifier,
            self.count * high_face * self.multiplier + self.modifier,
        )


def parse_dice(text: str) -> Dice:
    m = DICE_RE.match(text or "")
    if not m:
        raise ExprError(f"not a dice expression: {text!r} (expected e.g. 'd100', '2d10+25', '2d10x10')")
    count = int(m.group(1)) if m.group(1) else 1
    sides = int(m.group(2))
    mult = int(m.group(3)) if m.group(3) else 1
    mod = int(m.group(5) or 0) * (-1 if m.group(4) == "-" else 1)
    if mult < 1 or mult > 10000:
        raise ExprError(f"dice multiplier out of range in {text!r}")
    if count < 1 or count > 100:
        raise ExprError(f"dice count out of range in {text!r}")
    if sides < 2 or sides > 1000:
        raise ExprError(f"dice sides out of range in {text!r}")
    return Dice(count, sides, mod, mult)


# --- expression AST --------------------------------------------------------------------


@dataclass(frozen=True)
class Num:
    value: float


@dataclass(frozen=True)
class Name:
    path: tuple[str, ...]


@dataclass(frozen=True)
class Unary:
    op: str
    operand: Node


@dataclass(frozen=True)
class Binary:
    op: str
    left: Node
    right: Node


@dataclass(frozen=True)
class Call:
    func: str
    args: tuple[Node, ...]


Node = Num | Name | Unary | Binary | Call

TOKEN_RE = re.compile(
    r"\s*(?:(?P<num>\d+(?:\.\d+)?)|(?P<name>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)"
    r"|(?P<op>==|!=|<=|>=|[<>+\-*/(),]))"
)
KEYWORDS = frozenset({"and", "or", "not"})
# Binding power for binary operators (higher binds tighter).
BINARY = {
    "or": 1, "and": 2,
    "==": 3, "!=": 3, "<": 4, "<=": 4, ">": 4, ">=": 4,
    "+": 5, "-": 5, "*": 6, "/": 6,
}  # fmt: skip


def _tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    pos = 0
    text = text.rstrip()
    while pos < len(text):
        m = TOKEN_RE.match(text, pos)
        if not m or m.end() == pos:
            raise ExprError(f"unexpected character at {pos} in {text!r}")
        tokens.append(m.group("num") or m.group("name") or m.group("op"))
        pos = m.end()
    return tokens


class _Parser:
    def __init__(self, text: str):
        self.text = text
        self.tokens = _tokenize(text)
        self.i = 0

    def peek(self) -> str | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def take(self, expected: str | None = None) -> str:
        tok = self.peek()
        if tok is None or (expected is not None and tok != expected):
            raise ExprError(f"expected {expected or 'a value'} in {self.text!r}")
        self.i += 1
        return tok

    def parse(self) -> Node:
        if not self.tokens:
            raise ExprError("empty expression")
        node = self.expr(0)
        if self.peek() is not None:
            raise ExprError(f"unexpected {self.peek()!r} in {self.text!r}")
        return node

    def expr(self, min_bp: int) -> Node:
        left = self.atom()
        while (op := self.peek()) in BINARY and BINARY[op] > min_bp:
            self.take()
            left = Binary(op, left, self.expr(BINARY[op]))
        return left

    def atom(self) -> Node:
        tok = self.take()
        if tok == "(":
            node = self.expr(0)
            self.take(")")
            return node
        if tok in ("-", "not"):
            return Unary(tok, self.expr(5 if tok == "-" else 2))
        if tok[0].isdigit():
            return Num(float(tok))
        if tok[0].isalpha() or tok[0] == "_":
            if tok in KEYWORDS:
                raise ExprError(f"unexpected {tok!r} in {self.text!r}")
            if self.peek() == "(":
                if tok not in FUNCTIONS:
                    raise ExprError(f"unknown function {tok!r} in {self.text!r}")
                self.take("(")
                args = [self.expr(0)]
                while self.peek() == ",":
                    self.take(",")
                    args.append(self.expr(0))
                self.take(")")
                return Call(tok, tuple(args))
            return Name(tuple(tok.split(".")))
        raise ExprError(f"unexpected {tok!r} in {self.text!r}")


def parse_expr(text: str) -> Node:
    return _Parser(text).parse()


def names_in(node: Node) -> list[tuple[str, ...]]:
    """Every dotted name an expression reads, in order."""
    match node:
        case Name(path):
            return [path]
        case Unary(_, operand):
            return names_in(operand)
        case Binary(_, left, right):
            return names_in(left) + names_in(right)
        case Call(_, args):
            return [p for a in args for p in names_in(a)]
    return []
