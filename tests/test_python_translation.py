"""Перенос между ручным Python и Linza. Выполняем только свои модели."""
from itertools import product
from pathlib import Path
import unittest

from linza._interpret import execute
from linza.codegen import drift, generate
from linza.parser import parse, parse_file


WINDOW = Path(__file__).resolve().parents[1] / "examples/python/linza/window.linza"


def fits(offset, width, count):
    if width <= 0:
        return False
    return 0 <= offset // width < count


def translated(doc):
    namespace = {}
    exec(generate(doc), namespace)
    return namespace


class Window(unittest.TestCase):
    def test_round_trip(self):
        doc = parse_file(WINDOW)
        self.assertFalse(drift(doc))
        target = translated(doc)["fits"]
        fn, = doc.nodes
        for x, w, n in product(range(-10, 11), range(-2, 5), range(5)):
            with self.subTest(x=x, w=w, n=n):
                expected = 0 <= x < w * n
                env = dict(offset=x, width=w, count=n)
                self.assertIs(fits(x, w, n), expected)
                self.assertIs(execute(fn.children, env), expected)
                self.assertIs(target(x, w, n), expected)

    def test_chain_effects_are_lost_in_the_value_projection(self):
        def observe(predicate, samples):
            stream = iter(samples)
            events = []

            def read():
                value = next(stream)
                events.append(value)
                return value

            return predicate(read), events

        once = lambda read: 0 <= read() < 1
        twice = lambda read: 0 <= read() and read() < 1
        self.assertEqual(observe(once, [0, 0]), (True, [0]))
        self.assertEqual(observe(twice, [0, 0]), (True, [0, 0]))
        self.assertEqual(observe(once, [0, 1]), (True, [0]))
        self.assertEqual(observe(twice, [0, 1]), (False, [0, 1]))
        self.assertEqual(observe(twice, [-1]), (False, [-1]))

    def test_domain_and_subclass(self):
        class Distance(int):
            def __floordiv__(self, other):
                raise AssertionError("вызван пользовательский оператор")

        target = translated(parse_file(WINDOW))["fits"]
        for x in (Distance(0), True, 0.0):
            with self.assertRaises(TypeError):
                target(x, 0, -1)
        with self.assertRaises(TypeError):
            target(Distance(0), 1, 1)
        with self.assertRaises(ValueError):
            target(0, 0, -1)

    def test_mutations(self):
        source = WINDOW.read_text(encoding="utf-8")
        for before, after, args in [
            ("index < count", "index <= count", (4, 2, 2)),
            ("0 <= index", "0 < index", (0, 2, 1)),
        ]:
            mutant = translated(parse(source.replace(before, after)))["fits"]
            self.assertIsNot(mutant(*args), fits(*args))
        moved = source.replace("      let index = offset // width\n", "").replace(
            "    if width", "    let index = offset // width\n    if width")
        with self.assertRaises(ZeroDivisionError):
            translated(parse(moved))["fits"](0, 0, 1)


class Grouping(unittest.TestCase):
    def test_long_left_chain(self):
        prefix = 'linza 1\nmodule m "М"\nfn f(x: int) -> int "Разность"\n  return x'
        for length in (200, 201, 250):
            fn = translated(parse(prefix + " - 1" * length))["f"]
            self.assertEqual(fn(8), 8 - length)

    def test_compact_preserves_grouping_and_skips(self):
        chain = ' - 1' * 210
        source = f'''linza 1
module m "М"
fn f(x: int) -> bool "Сравнение"
  let y = x{chain}
  let z = (y + 3) * 2 // 3 % 5 - (4 - 1)
  return (z == 0) == (x == 200) and (y == 0 or 10 // y > 0)
'''
        fn = translated(parse(source))["f"]
        for x in range(195, 220):
            y = x - 210
            z = ((y + 3) * 2 // 3) % 5 - 3
            self.assertIs(fn(x), ((z == 0) == (x == 200)) and (y == 0 or 10 // y > 0))

    def test_first_error_matches_operation(self):
        # Эталон берём у текущего Python, без фиксированных строк CPython.
        prefix = 'linza 1\nmodule m "М"\nfn f(x: int) -> bool "Порядок"\n  return '
        for first, second, oracle in (
            ("//", "%", lambda x: 1 // x),
            ("%", "//", lambda x: 1 % x),
        ):
            expr = f"1 {first} x == 0 and 1 {second} x == 0"
            fn = translated(parse(prefix + expr))["f"]
            with self.assertRaises(ZeroDivisionError) as expected:
                oracle(0)
            with self.assertRaises(ZeroDivisionError) as actual:
                fn(0)
            self.assertEqual(actual.exception.args, expected.exception.args)

    def test_dead_and_live_unary_chains(self):
        for op, count in (("-", 199), ("-", 202), ("not ", 201)):
            operand = "x" if op == "-" else "(x == 1)"
            suffix = " == -1" if op == "-" else ""
            expr = op * count + operand + suffix
            doc = parse(f'''linza 1
module m "М"
fn f(x: int, skip: bool) -> bool "Выбор"
  return True or {expr}
fn g(x: int, skip: bool) -> bool "Вычисление"
  requires skip or x != 0
  ensures skip or (result == ({expr}))
  return skip or ({expr})
''')
            ns = translated(doc)
            for x in (-1, 0, 1):
                self.assertIs(ns["f"](x, False), True)
                self.assertIs(ns["g"](x, True), True)
                if x:
                    expected = x != 1 if op != "-" else (-1)**count * x == -1
                    self.assertIs(ns["g"](x, False), expected)
            with self.assertRaises(ValueError):
                ns["g"](0, False)

    def test_precedence_against_parenthesized_python(self):
        import ast
        from linza.codegen import _expr

        def tree(source):
            return ast.dump(ast.parse(source, mode="eval"))

        # Все упорядоченные пары двоичных операторов на обеих сторонах.
        # Здесь проверяем синтаксис до сортировки, без исполнения.
        ops = "+ - * // % == != < > <= >= and or".split()
        for outer, inner, side in product(ops, ops, (0, 1)):
            operands = ["x", "y"]
            operands[side] = f"(a {inner} b)"
            source = f"{operands[0]} {outer} {operands[1]}"
            body = 'linza 1\nmodule m "М"\nfn f() -> int "Ф"\n  return '
            expr = parse(body + source).nodes[0].children[0].expr
            # Python сворачивает левую группу одинаковых связок в один BoolOp.
            expected = source.replace("(", "").replace(")", "") if (
                side == 0 and outer == inner and outer in ("and", "or")) else source
            for style in ("full", "left", "precedence"):
                actual = _expr(expr, style)
                self.assertEqual(tree(actual), tree(source if style == "full" else expected),
                                 (style, source))

    def test_composed_trees(self):
        from random import Random
        from linza.codegen import _render
        from linza.semantic import check

        rng = Random(31)

        def term(sort, depth):
            if not depth:
                return rng.choice(("x", "0", "1", "2") if sort == "int" else ("True", "False"))
            if sort == "int":
                op = rng.choice(("+", "-", "*", "//", "%", "neg"))
                if op == "neg":
                    return f"(-{term(sort, depth - 1)})"
            else:
                op = rng.choice(("and", "or", "not", "==", "!=", "<", ">="))
                if op == "not":
                    return f"(not {term(sort, depth - 1)})"
                if op in ("<", ">=") or (op in ("==", "!=") and rng.randrange(2)):
                    sort = "int"
            left = term(sort, depth - 1)
            right = term(sort, rng.randrange(depth))
            return f"({left} {op} {right})"

        def observe(fn, x):
            try:
                value = fn(x)
            except ZeroDivisionError as exc:
                return type(exc), exc.args
            return type(value), value

        for sort, _ in product(("int", "bool"), range(40)):
            source = term(sort, 5)
            doc = parse(f'linza 1\nmodule m "М"\nfn f(x: int) -> {sort} "Ф"\n  return {source}')
            check(doc)
            oracle = eval("lambda x: " + source, {"__builtins__": {}})
            for style in ("full", "left", "precedence"):
                ns = {}
                exec(_render(doc, style), ns)
                for x in range(-2, 3):
                    self.assertEqual(observe(ns["f"], x), observe(oracle, x),
                                     (source, style, x))

    def test_deep_right_subtree_and_error_order(self):
        source = f'''linza 1
module m "М"
fn f(x: int, skip: bool) -> bool "Порядок"
  requires skip or x >= 0
  ensures skip or result
  let y = 8 - (4 - ({"-" * 201}x))
  return skip or ((not (y < 0)) == True and 1 % x + 1 // x >= 0)
'''
        fn = translated(parse(source))["f"]
        self.assertIs(fn(0, True), True)
        self.assertIs(fn(4, False), True)
        with self.assertRaises(AssertionError):
            fn(5, False)
        with self.assertRaises(ValueError):
            fn(-1, False)
        with self.assertRaises(ZeroDivisionError) as first:
            1 % 0
        with self.assertRaises(ZeroDivisionError) as actual:
            fn(0, False)
        self.assertEqual(first.exception.args, actual.exception.args)


def pack(items, size, limit):
    if items == 0:
        boxes = 0
    else:
        boxes = -(-items // size)
    return boxes <= limit


class BranchBindings(unittest.TestCase):
    def test_return_in_each_branch(self):
        doc = parse_file(WINDOW.with_name("packing.linza"))
        self.assertFalse(drift(doc))
        target = translated(doc)["fits"]
        fn, = doc.nodes
        for items, size, limit in product(range(13), range(5), range(5)):
            if items and not size:
                with self.assertRaises(ValueError):
                    target(items, size, limit)
                with self.assertRaises(ZeroDivisionError):
                    pack(items, size, limit)
                continue
            expected = items <= size * limit
            env = dict(items=items, size=size, limit=limit)
            self.assertIs(pack(**env), expected)
            self.assertIs(target(**env), expected)
            self.assertIs(execute(fn.children, env), expected)

    def test_integer_boundary_and_contract_mutants(self):
        from math import ceil
        from sys import float_info

        path = WINDOW.with_name("packing.linza")
        source = path.read_text(encoding="utf-8")
        target = translated(parse(source))["fits"]
        limit = 2 ** float_info.mant_dig
        self.assertIs(target(limit + 1, 1, limit), False)
        if float_info.radix == 2 and float_info.rounds == 1:
            self.assertEqual(ceil((limit + 1) / 1), limit)
        floor = source.replace("-(-items // size)", "items // size")
        with self.assertRaisesRegex(AssertionError, "packing.linza:6"):
            translated(parse(floor))["fits"](1, 2, 0)
        weaker = source.replace("result == (items <= limit * size)",
                                "not result or items <= limit * size")
        mutant = translated(parse(weaker.replace("boxes <= limit", "boxes < limit")))["fits"]
        self.assertIs(mutant(0, 0, 0), False)
        self.assertIs(target(0, 0, 0), True)
        for args in ((-1, 1, 1), (0, -1, 0), (0, 0, -1)):
            with self.assertRaisesRegex(ValueError, "packing.linza:4"):
                target(*args)

    def test_unreachable_binding_and_generated_guards(self):
        from linza.model import LinzaError

        def bad(x):
            if False:
                type = 0
            return type(x)

        with self.assertRaises(UnboundLocalError):
            bad(1)
        source = '''linza 1
module m "М"
fn f(x: int) -> int "Значение"
  requires x >= 0
  ensures result == x
  if False
    let type = False
    let ValueError = 0
  else
    let type = x
  let type = x
  return type
'''
        fn = translated(parse(source))["f"]
        self.assertEqual(fn(2), 2)
        with self.assertRaises(TypeError):
            fn(True)
        with self.assertRaises(ValueError):
            fn(-1)
        with self.assertRaisesRegex(LinzaError, "type недоступно"):
            generate(parse(source.replace("  let type = x\n  return", "  return")))
