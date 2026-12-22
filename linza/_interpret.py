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
    # Кадр (узел, None) ждёт первый операнд. Иначе в нём уже
    # сохранён левый операнд строгой операции, включая 0 или False.
    pending = []
    while True:
        while expr.args:
            pending.append((expr, None))
            expr = expr.args[0]
        value = env[expr.value] if expr.op == "name" else expr.value
        while pending:
            parent, left = pending.pop()
            op = parent.op
            if left is not None:
                value = _BINARY[op](left, value)
            elif len(parent.args) == 1:
                value = _UNARY[op](value)
            elif (op == "and" and not value) or (op == "or" and value):
                continue
            else:
                # Для and/or при продолжении ответом будет сам правый
                # операнд. Строгой операции понадобится ещё один кадр.
                if op not in ("and", "or"):
                    pending.append((parent, value))
                expr = parent.args[1]
                break
        else:
            return value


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
    pending = [expr]
    while pending:
        item = pending.pop()
        if item.op == "int":
            yield item.value
        pending.extend(reversed(item.args))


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
