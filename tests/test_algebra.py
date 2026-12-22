"""Конечная алгебра исходов и её реализация в Linza 1 и Python."""

import unittest
from itertools import product
from pathlib import Path

from linza._interpret import ContractError, execute, probes, violated
from linza.codegen import generate
from linza.parser import parse


def model(body):
    doc = parse(f'''linza 1
module logic "Порядок"
fn decide(x: int, y: int) -> bool "Решение"
{body}
''')
    namespace = {}
    # Только фиксированные модели этого теста, без чтения целевых файлов.
    exec(generate(doc), namespace)
    return doc.nodes[0], namespace["decide"]


def outcome(call):
    try:
        value = call()
    except ZeroDivisionError:
        return "E"
    except ContractError as error:
        if not isinstance(error.__cause__, ZeroDivisionError):
            raise
        return "E"
    if type(value) is not bool:
        raise AssertionError(value)
    return "T" if value else "F"


class Algebra(unittest.TestCase):
    def test_quota_example_and_its_missing_boundary(self):
        chapter = Path(__file__).resolve().parents[1] / "docs/python/logic.md"
        source = chapter.read_text(encoding="utf-8").split("```linza\n", 1)[1].split("```", 1)[0]
        doc = parse(source)
        fn, = doc.nodes
        namespace = {}
        exec(generate(doc), namespace)
        # Независимый интервал истинности. В теле нет литерала 5.
        accepted = set(range(1, 6))
        selected = {x for x, in probes(fn)}
        self.assertEqual(selected & accepted, {1, 2})
        self.assertNotIn(6, selected)
        for limit, witness in ((4, 5), (6, 6)):
            mutant = set(range(1, limit + 1))
            self.assertEqual(accepted & selected, mutant & selected)
            self.assertEqual(accepted ^ mutant, {witness})
        for x in sorted(selected | accepted | {6}):
            with self.subTest(x=x):
                self.assertIs(execute(fn.children, {"x": x}), x in accepted)
                self.assertIs(namespace["enough"](x), x in accepted)

    def test_tables_and_transposition(self):
        # Независимый оракул. Строки и столбцы идут в порядке T F E.
        tables = {"and": ("TFE", "FFF", "EEE"), "or": ("TTT", "TFE", "EEE")}
        inputs = (1, -1, 0)
        for op, rows in tables.items():
            fn, decide = model(f"  return 1 // x > 0 {op} 1 // y > 0")
            for i, j in product(range(3), repeat=2):
                with self.subTest(op=op, p="TFE"[i], q="TFE"[j]):
                    x, y = inputs[i], inputs[j]
                    expected = rows[i][j]
                    self.assertEqual(expected, outcome(lambda: execute(
                        fn.children, {"x": x, "y": y})))
                    self.assertEqual(expected, outcome(lambda: decide(x, y)))
                    conflict = {"TFE"[i], "TFE"[j]} == {"E", "F" if op == "and" else "T"}
                    self.assertEqual(expected != rows[j][i], conflict)

    def test_first_error_when_both_operands_fail(self):
        # Эталон на текущем Python, без предположений о тексте сообщений.
        for left, right, reference in (
            ("//", "%", lambda x: 1 // x),
            ("%", "//", lambda x: 1 % x),
        ):
            with self.assertRaises(ZeroDivisionError) as first:
                reference(0)
            for op in ("and", "or"):
                with self.subTest(op=op, left=left):
                    fn, decide = model(f"  return 1 {left} x == 0 {op} 1 {right} x == 0")
                    with self.assertRaises(ContractError) as wrapped:
                        execute(fn.children, {"x": 0, "y": 1})
                    cause = wrapped.exception.__cause__
                    self.assertIsInstance(cause, ZeroDivisionError)
                    self.assertEqual(cause.args, first.exception.args)
                    with self.assertRaises(ZeroDivisionError) as generated:
                        decide(0, 1)
                    self.assertEqual(generated.exception.args, first.exception.args)

    def test_guard_order_in_contracts(self):
        for kind, rejection in (("requires", ValueError), ("ensures", AssertionError)):
            for reverse in (False, True):
                with self.subTest(kind=kind, reverse=reverse):
                    conditions = ["x != 0", "10 // x > 1"]
                    if reverse:
                        conditions.reverse()
                    body = "".join(f"  {kind} {p}\n" for p in conditions)
                    fn, decide = model(body + "  return True")
                    env = {"x": 0, "y": 1}
                    if kind == "ensures":
                        env["result"] = True
                    if reverse:
                        with self.assertRaises(ContractError) as caught:
                            violated(fn, kind, env)
                        self.assertIsInstance(caught.exception.__cause__, ZeroDivisionError)
                        with self.assertRaises(ZeroDivisionError):
                            decide(0, 1)
                    else:
                        self.assertEqual(4, violated(fn, kind, env))
                        with self.assertRaises(rejection):
                            decide(0, 1)
                    self.assertIs(decide(5, 1), True)

    def test_extracting_partial_term_changes_domain(self):
        for body, expected in (
            ("  return x == 0 or 10 // x > 1", "T"),
            ("  let q = 10 // x\n  return x == 0 or q > 1", "E"),
        ):
            with self.subTest(body=body):
                fn, decide = model(body)
                self.assertEqual(expected, outcome(lambda: execute(
                    fn.children, {"x": 0, "y": 1})))
                self.assertEqual(expected, outcome(lambda: decide(0, 1)))
