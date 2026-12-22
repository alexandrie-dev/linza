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

    def test_share_continuations(self):
        chapter = Path(__file__).resolve().parents[1] / "docs/python/logic.md"
        section = chapter.read_text(encoding="utf-8").split("### Куда передавать продолжение")[1]
        source = section.split("```linza\n", 1)[1].split("```", 1)[0]
        # Расчёт по вместимости групп, без деления и остатка.
        values = [0, 12, 6, 4, 3, 2, 2, 1, 1, 1, 1, 1, 1, 0]
        moved = source.replace("  step allocate", "  let d = 12 // x\n  step allocate")
        for change, program in (
            ("original", source),
            ("unused", source.replace("12 % x", "0")),
            ("early", source.replace("return 0", "return 1")),
            ("moved", moved.replace("let q = 12 // x", "let q = d")),
        ):
            doc = parse(program)
            fn, = doc.nodes
            namespace = {}
            exec(generate(doc), namespace)
            share = namespace["share"]
            body_ok, call_ok, ones = set(), set(), set()
            for x in range(-1, 14):
                with self.subTest(change=change, x=x):
                    env = {"x": x}
                    allowed = 0 <= x <= 10
                    self.assertEqual(violated(fn, "requires", env) is None, allowed)
                    if change == "moved" and x == 0:
                        with self.assertRaises(ContractError) as error:
                            execute(fn.children, env)
                        self.assertIsInstance(error.exception.__cause__, ZeroDivisionError)
                        with self.assertRaises(ZeroDivisionError):
                            share(x)
                        continue
                    expected = -12 if x == -1 else values[x]
                    bad_return = change == "early" and x == 0
                    if bad_return:
                        expected = 1
                    result = execute(fn.children, env)
                    self.assertIs(type(result), int)
                    self.assertEqual(result, expected)
                    if violated(fn, "ensures", {"x": x, "result": result}) is None:
                        body_ok.add(x)
                    if not allowed:
                        with self.assertRaises(ValueError):
                            share(x)
                    elif bad_return:
                        with self.assertRaises(AssertionError):
                            share(x)
                    else:
                        answer = share(x)
                        self.assertIs(type(answer), int)
                        self.assertEqual(answer, expected)
                        call_ok.add(x)
                        if answer == 1:
                            ones.add(x)
            start = 1 if change in ("early", "moved") else 0
            self.assertEqual(body_ok, set(range(start, 13)))
            self.assertEqual(call_ok, set(range(start, 11)))
            self.assertEqual(ones, {7, 8, 9, 10})

    def test_share_across_chapters(self):
        chapters = Path(__file__).resolve().parents[1] / "docs/python"
        graphs = []
        for name in ("logic", "contracts"):
            text = (chapters / f"{name}.md").read_text(encoding="utf-8")
            source, = (part.split("```", 1)[0] for part in text.split("```linza\n")[1:]
                       if "\nfn share(" in part.split("```", 1)[0])
            doc = parse(source)
            fn, = doc.nodes
            namespace = {}
            exec(generate(doc), namespace)
            graph = set()
            for x in range(14):
                y = execute(fn.children, {"x": x})
                if violated(fn, "ensures", {"x": x, "result": y}) is None:
                    graph.add((x, y))
                if x <= 10:
                    self.assertEqual(namespace["share"](x), y)
                else:
                    with self.assertRaises(ValueError):
                        namespace["share"](x)
            graphs.append(graph)
        strong, weak = graphs
        self.assertEqual(weak - strong, {(13, 0)})
        self.assertFalse(strong - weak)
        for graph in graphs:
            self.assertEqual({x for x, y in graph if x <= 10 and y <= 3},
                             {0, 4, 5, 6, 7, 8, 9, 10})

    def test_block_composition(self):
        # Строка задаёт выход префикса, столбец — исход продолжения.
        expected = {"T": "TTT", "F": "FFF", "E": "EEE", "N": "TFE"}
        terms = {"T": "True", "F": "False", "E": "1 // x == 0"}
        seen = set()
        for guard, early, local, tail in product(terms, repeat=4):
            body = f"""  step first "Префикс"
    if {terms[guard]}
      return {terms[early]}
    else
      let a = {terms[local]}
  return {terms[tail]}"""
            fn, decide = model(body)
            env = {"x": 0, "y": 0}
            prefix = {"T": early, "F": "E" if local == "E" else "N", "E": "E"}[guard]
            seen.add((prefix, tail))
            answer = expected[prefix]["TFE".index(tail)]
            with self.subTest(body=body):
                self.assertEqual(outcome(lambda: execute(fn.children, env)), answer)
                self.assertEqual(outcome(lambda: decide(0, 0)), answer)
        self.assertEqual(seen, set(product("TFEN", "TFE")))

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

    def test_definedness_in_separating_contexts(self):
        # Одна строка соответствует исходу, столбцы — проверяемым значениям.
        # Оракул задан явно, включая нулевую строку для ошибки.
        for terms, constants, rows in (
            (("False", "True", "1 // x == 0"), ("False", "True"),
             ("10", "01", "00")),
            (("-1", "0", "1", "1 % x"), ("-1", "0", "1"),
             ("100", "010", "001", "000")),
        ):
            observations = []
            for term, row in zip(terms, rows):
                bits = ""
                for constant in constants:
                    with self.subTest(term=term, constant=constant):
                        fn, decide = model(
                            f"  return ({term}) == ({constant}) or 1 // 0 == 0")
                        direct = outcome(lambda: execute(fn.children, {"x": 0, "y": 0}))
                        self.assertEqual(direct, outcome(lambda: decide(0, 0)))
                        self.assertIn(direct, ("T", "E"))
                        bits += "1" if direct == "T" else "0"
                self.assertEqual(bits, row)
                observations.append(bits)
            self.assertEqual(len(set(observations)), len(terms))

    def test_context_with_a_parameter_separates_only_constants_in_this_family(self):
        for term, domain in (("-1", {-1}), ("0", {0}), ("1", {1}),
                             ("x + 1", set()), ("x - 1", set())):
            fn, decide = model(f"  return ({term}) == x or 1 // 0 == 0")
            for x in range(-2, 3):
                with self.subTest(term=term, x=x):
                    expected = "T" if x in domain else "E"
                    self.assertEqual(outcome(lambda: execute(
                        fn.children, {"x": x, "y": 0})), expected)
                    self.assertEqual(outcome(lambda: decide(x, 0)), expected)

    def test_extraction_preserves_first_error_exactly_when_labels_match(self):
        def observe(call):
            try:
                value = call()
            except ContractError as error:
                self.assertIsInstance(error.__cause__, ZeroDivisionError)
                return error.__cause__.args
            except ZeroDivisionError as error:
                return error.args
            self.assertIs(type(value), bool)
            return value

        terms = {
            "True": True, "False": False,
            "1 // x == 0": observe(lambda: 1 // 0),
            "1 % x == 0": observe(lambda: 1 % 0),
        }
        for op, p, q in product(("and", "or"), terms, terms):
            with self.subTest(op=op, p=p, q=q):
                left, right = terms[p], terms[q]
                proceeds = left is (op == "and")
                original = right if proceeds else left
                extracted = right if isinstance(right, tuple) else original
                for body, expected in (
                    (f"  return {p} {op} {q}", original),
                    (f"  let t = {q}\n  return {p} {op} t", extracted),
                ):
                    fn, decide = model(body)
                    self.assertEqual(observe(lambda: execute(
                        fn.children, {"x": 0, "y": 0})), expected)
                    self.assertEqual(observe(lambda: decide(0, 0)), expected)
