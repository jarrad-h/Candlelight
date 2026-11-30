"""Evaluates the expression language from ``data/expr.py`` against engine values. Pure.

Names resolve through a ``lookup(path) -> number`` callable, so the same evaluator serves
system mechanics (stats, saves, vars, inputs) and module conditions (flags, clues, visited).
Booleans are 1/0; division by zero yields 0 rather than an exception (a rules quirk should
never crash a session; the validator catches bad schemas ahead of play).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from functools import lru_cache

from candlelight.data.expr import Binary, Call, Name, Node, Num, Unary, parse_expr

Lookup = Callable[[tuple[str, ...]], float]


class EvalError(ValueError):
    pass


@lru_cache(maxsize=4096)
def _parsed(text: str) -> Node:
    return parse_expr(text)


def _num(v: object) -> float:
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, int | float):
        return float(v)
    return 1.0 if v else 0.0


def evaluate(text: str, lookup: Lookup) -> float:
    return _eval(_parsed(text), lookup)


def evaluate_int(text: str, lookup: Lookup) -> int:
    return int(math.floor(evaluate(text, lookup) + 1e-9))


def truthy(text: str | None, lookup: Lookup) -> bool:
    return True if text is None else evaluate(text, lookup) != 0


def _eval(node: Node, lookup: Lookup) -> float:
    match node:
        case Num(v):
            return v
        case Name(path):
            return _num(lookup(path))
        case Unary("-", x):
            return -_eval(x, lookup)
        case Unary("not", x):
            return 0.0 if _eval(x, lookup) else 1.0
        case Binary(op, left, right):
            if op == "and":
                return 1.0 if _eval(left, lookup) and _eval(right, lookup) else 0.0
            if op == "or":
                return 1.0 if _eval(left, lookup) or _eval(right, lookup) else 0.0
            a, b = _eval(left, lookup), _eval(right, lookup)
            match op:
                case "+":
                    return a + b
                case "-":
                    return a - b
                case "*":
                    return a * b
                case "/":
                    return a / b if b else 0.0
                case "==":
                    return float(a == b)
                case "!=":
                    return float(a != b)
                case "<":
                    return float(a < b)
                case "<=":
                    return float(a <= b)
                case ">":
                    return float(a > b)
                case ">=":
                    return float(a >= b)
        case Call(func, args):
            vals = [_eval(a, lookup) for a in args]
            match func:
                case "min":
                    return min(vals)
                case "max":
                    return max(vals)
                case "floor":
                    return float(math.floor(vals[0]))
                case "ceil":
                    return float(math.ceil(vals[0]))
                case "abs":
                    return abs(vals[0])
    raise EvalError(f"cannot evaluate {node!r}")
