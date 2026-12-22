"""Finite models for docs/python/choice.md, checked against both executions."""
from functools import lru_cache
from itertools import product
from textwrap import indent
import unittest

from linza import LinzaError, parse
from linza.semantic import check
from linza._interpret import ContractError, execute
from linza.codegen import generate


# N continues, 0 and 1 return early, E fails. Every block has a structural
# fall-through path. The local name disappears at the end of its branch.
ACTIONS = ("N", "0", "1", "E")
TESTS = {"T": "True", "F": "False", "E": "1 // 0 == 0"}


def choice(condition, yes, no):
    return f"if {condition}\n{indent(yes, '  ')}\nelse\n{indent(no, '  ')}"


def action(outcome):
    statement = {"N": "let local = 1", "E": "let local = 1 // 0",
                 "0": "return 0", "1": "return 1"}[outcome]
    return choice("True", statement, "let local = 0")


def sequence(first, second):
    return first + "\n" + second


@lru_cache(maxsize=None)
def run(block):
    source = ('linza 1\nmodule experiment "Two exits"\nfn f() -> int "Observe"\n'
              + indent(block, "  ") + "\n  return 2\n")
    doc = parse(source)
    namespace = {}
    exec(generate(doc), namespace)
    try:
        model = execute(doc.nodes[0].children, {})
    except ContractError:
        model = "E"
    try:
        python = namespace["f"]()
    except ZeroDivisionError:
        python = "E"
    if model != python:
        raise AssertionError((source, model, python))
    return model


class ChoiceLaws(unittest.TestCase):
    def test_move_continuation_inside(self):
        for p, a, b, u in product(TESTS.values(), ACTIONS, ACTIONS, ACTIONS):
            left = sequence(choice(p, action(a), action(b)), action(u))
            right = choice(p, sequence(action(a), action(u)), sequence(action(b), action(u)))
            self.assertEqual(run(left), run(right), (p, a, b, u))

    def test_move_test_outside(self):
        for s, p, q in product(ACTIONS, TESTS, TESTS):
            equal_for_all = True
            for a, b in product(ACTIONS, repeat=2):
                left = sequence(action(s), choice(TESTS[p], action(a), action(b)))
                right = choice(TESTS[q], sequence(action(s), action(a)),
                               sequence(action(s), action(b)))
                agrees = run(left) == run(right)
                if (a, b) == ("0", "1"):
                    separating_pair = agrees
                equal_for_all = equal_for_all and agrees
            expected = {"N": p == q, "0": q != "E", "1": q != "E", "E": True}[s]
            self.assertEqual((equal_for_all, separating_pair), (expected, expected), (s, p, q))

    def test_pulling_a_test_back_through_a_binding(self):
        def model(body):
            return parse('linza 1\nmodule m "M"\nfn f(x: int) -> int "Sign"\n'
                         + indent(body, "  ") + "\n")

        bind = "let t = x + 1"
        p, q = "t > 0", "x + 1 > 0"
        original = sequence(bind, choice(p, "return 1", "return 0"))
        moved = choice(q, sequence(bind, "return 1"), sequence(bind, "return 0"))
        for body in (original, moved):
            doc = model(body)
            scope = {}
            exec(generate(doc), scope)
            for x in range(-4, 5):
                expected = int(x >= 0)
                self.assertEqual(execute(doc.nodes[0].children, {"x": x}), expected)
                self.assertEqual(scope["f"](x), expected)

        # The same move cannot export a new binding from the branches.
        local = "let local = 1"
        check(model(sequence(bind, choice(p, local, local)) + "\nreturn t"))
        branch = sequence(bind, local)
        with self.assertRaisesRegex(LinzaError, "имя t недоступно"):
            check(model(choice(q, branch, branch) + "\nreturn t"))

    def test_packing_guard_and_early_return(self):
        p = "-(-items // size) <= limit"
        guarded = f"items != 0 and {p}"
        capacity = "items <= limit * size"
        prefix = ('linza 1\nmodule packing "Packing"\n'
                  'fn fits(items: int, size: int, limit: int) -> bool "Enough boxes"\n'
                  '  requires items >= 0 and size >= 0 and limit >= 0\n'
                  '  requires items == 0 or size > 0\n')

        def translate(body):
            scope = {}
            exec(generate(parse(prefix + indent(body, "  ") + "\n")), scope)
            return scope["fits"]

        def move(test):
            body = choice("items == 0", "return True", "let remaining = items")
            return translate(f"let enough = {test}\n{body}\nreturn enough")

        unsafe = move(p)
        with self.assertRaises(ZeroDivisionError):
            unsafe(0, 0, 0)
        self.assertIs(translate("return " + guarded)(0, 0, 0), False)
        for fn in (move(guarded), move(capacity), translate("return " + capacity)):
            with self.assertRaises(ValueError):
                fn(1, 0, 0)
            for items, size, limit in product(range(15), range(6), range(5)):
                if not size and items:
                    continue
                expected = items == 0 or -(-items // size) <= limit
                self.assertIs(fn(items, size, limit), expected, (items, size, limit))
