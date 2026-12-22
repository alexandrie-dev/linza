"""Прямое вычисление дерева Linza без Python-кода транслятора."""

import operator
from itertools import product

from .model import Expr, Node


_BINARY = {
    "+": operator.add, "-": operator.sub, "*": operator.mul,
    "//": operator.floordiv, "%": operator.mod,
    "==": operator.eq, "!=": operator.ne, ">": operator.gt,
    "<": operator.lt, ">=": operator.ge, "<=": operator.le,
}
_UNARY = {"not": operator.not_, "-": operator.neg, "+": operator.pos}


def evaluate(expr: Expr, env: dict):
    op = expr.op
    if op in ("int", "bool"):
        return expr.value
    if op == "name":
        return env[expr.value]
    left = evaluate(expr.args[0], env)
    if len(expr.args) == 1:
        return _UNARY[op](left)
    if op == "and":
        return left and evaluate(expr.args[1], env)
    if op == "or":
        return left or evaluate(expr.args[1], env)
    return _BINARY[op](left, evaluate(expr.args[1], env))


class ContractError(ValueError):
    pass


def _value(node, env):
    try:
        return evaluate(node.expr, env)
    except ArithmeticError as exc:
        raise ContractError(f"строка {node.line}, {node.kind}: {exc}") from exc


def violated(fn, kind, env):
    for node in fn.children:
        if node.kind == kind and not _value(node, env):
            return node.line
    return None


def execute(nodes, env):
    for node in nodes:
        if node.kind == "return":
            return _value(node, env)
        if node.kind == "let":
            env[node.name] = _value(node, env)
        elif node.kind in ("if", "step"):
            block = node.children
            if node.kind == "if" and not _value(node, env):
                block = node.otherwise
            value = execute(block, env)
            if value is not None:
                return value
    return None


def _literals(expr):
    if expr.op == "int":
        yield expr.value
    for arg in expr.args:
        yield from _literals(arg)


def _constants(nodes):
    for node in nodes:
        if node.expr:
            yield from _literals(node.expr)
        yield from _constants(node.children)
        yield from _constants(node.otherwise)


def probes(fn: Node):
    """Все сочетания значений на выбранных границах, без усечения."""
    integers = dict.fromkeys((0, 1, -1))
    for n in _constants(fn.children):
        for candidate in (n, -n):
            integers.update(dict.fromkeys((candidate, candidate - 1, candidate + 1)))
    domains = [integers if t == "int" else (False, True) for _, t in fn.params]
    yield from product(*domains)
