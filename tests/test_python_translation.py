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
