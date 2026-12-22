import contextlib
import io
from itertools import product
from pathlib import Path
import tempfile
import unittest

from linza import parse, parse_file, LinzaError
from linza.cli import main
from linza.codegen import generate
from linza.layout import layout
from linza.semantic import check
from linza.zoom import zoom

HEADER = '''linza 1
module shop "Магазин"
fn sale(x: int) -> int "Цена #1"
'''
SHOP = HEADER + '''  uses Web.buy
  requires x >= 0
  ensures result >= 0
  step decide "Выбор"
    if x > 10
      return x - 1
    else
      return x
framework Web "Внешний интерфейс"
  port buy "Купить"
entity Order "Заказ"
  field amount: int "Сумма"
'''


class GrammarTests(unittest.TestCase):
    def test_nodes(self):
        doc = parse(SHOP)
        check(doc)
        fn, web, order = doc.nodes
        self.assertEqual(fn.params, [("x", "int")])
        self.assertEqual(fn.text, "Цена #1")
        self.assertEqual(fn.children[0].name, "Web.buy")
        self.assertEqual(web.children[0].kind, "port")
        self.assertEqual(order.children[0].type, "int")
        self.assertEqual(fn.children[-1].children[0].otherwise[0].line, 11)

    def test_precedence(self):
        doc = parse(HEADER + "  # проверяем\n  return not -x + 2 * 3 < 1 and True or False")
        expr = doc.nodes[0].children[0].expr
        ops = []
        while expr.args:
            ops.append(expr.op)
            if expr.op == "+":
                self.assertEqual(expr.args[1].op, "*")
            expr = expr.args[0]
        self.assertEqual(ops, ["or", "and", "not", "<", "+", "-"])
        self.assertEqual(expr.value, "x")

    def test_syntax_errors(self):
        for body in ["   return x", "\treturn x", "  return f(x)", "  return 3 / 2",
                     "  return 01", "  return 0 < x < 3", "  return x # текст",
                     "  if True\n    return x", "  ensures True\n  requires True",
                     "  step s \"нет конца", "  step s \"\"", "  let _x = 0",
                     "  return (1 + 2", "  return x.y"]:
            with self.subTest(body=body), self.assertRaisesRegex(LinzaError, r"shop.linza:[45]:"):
                parse(HEADER + body, "shop.linza")

    def test_physical_lines_and_zoom(self):
        for char in ("\x85", "\u2028", "\u2029"):
            title = "Цена" + char + "  return 42"
            text = HEADER.replace("Цена #1", title) + "  return 0"
            for ending in ("\n", "\r\n"):
                doc = parse(text.replace("\n", ending))
                check(doc)
                rows = zoom(doc, 2).splitlines()
                self.assertEqual(len(rows), 3)
                self.assertIn(f"\\u{ord(char):04x}", rows[1])
                self.assertEqual(doc.nodes[0].text, title)
                self.assertIn("return 0 [<input>:4]", rows[2])
        for pos in (0, 3):
            lines = text.split("\n")
            lines[pos] += "\r"
            with self.assertRaisesRegex(LinzaError, "LF или CRLF") as err:
                parse("\n".join(lines).replace("\r\n", "\r "))
            self.assertEqual(err.exception.line, pos + 1)

    def test_json_surrogates(self):
        template = HEADER + "  return 0"
        for code in (r"\ud800", r"\udfff"):
            with self.assertRaisesRegex(LinzaError, "одиночный суррогат") as err:
                parse(template.replace("Цена", code))
            self.assertEqual(err.exception.line, 3)
        pair = parse(template.replace("Цена", r"\ud83d\uded2"))
        self.assertEqual(pair.nodes[0].text, "🛒 #1")

    def test_signature_spaces(self):
        for space in ("\u00a0", "\u2003", "\u2028"):
            header = HEADER.replace("Цена #1", "Цена" + space + "#1")
            for params in ("", "  ", "x: int"):
                source = header.replace("x: int", params) + "  return 0"
                doc = parse(source)
                check(doc)
                self.assertEqual(doc.nodes[0].text, "Цена" + space + "#1")
                broken = source.replace("sale(", "sale(" + space)
                with self.subTest(space=space, params=params), self.assertRaises(LinzaError) as err:
                    parse(broken)
                self.assertEqual(err.exception.line, 3)
                self.assertIn(f"U+{ord(space):04X}", err.exception.message)

    def test_structural_paths(self):
        for left, right, tail, wrapped in product((False, True), repeat=4):
            with self.subTest(left=left, right=right, tail=tail, wrapped=wrapped):
                lines = ["if True", "  return x" if left else "  let y = x",
                         "else", "  return x" if right else "  let y = x"]
                if wrapped:
                    lines = ['step choose "Выбор"'] + ["  " + line for line in lines]
                if tail:
                    lines.append("return x")
                doc = parse(HEADER + "\n".join("  " + line for line in lines))
                # Оракул перечисляет пути, в том числе ветвь else при if True.
                paths = [[branch] + ([True] if tail else []) for branch in (left, right)]
                if all(True in path[:-1] for path in paths):
                    with self.assertRaisesRegex(LinzaError, "недостижимая строка"):
                        check(doc)
                elif any(True not in path for path in paths):
                    with self.assertRaisesRegex(LinzaError, "не все пути"):
                        check(doc)
                else:
                    check(doc)

    def test_hoist(self):
        def outcome(body):
            ns = {}
            exec(generate(parse(HEADER + body)), ns)
            try:
                return ns["sale"](0)
            except ZeroDivisionError:
                return "E"

        guards = {"True": True, "False": False, "1 % x == 0": "E"}
        answers = {"0": 0, "1": 1, "1 % x": "E"}
        values = {"2": 2, "1 // x": "E"}
        for b, a, e in product(guards, answers, values):
            with self.subTest(b=b, a=a, e=e):
                branch = f"  if {b}\n    return {a}\n  else\n"
                binding = f"  let u = {e}\n"
                before = outcome(branch + "  " + binding + "    return u")
                after = outcome(binding + branch + "    return u")
                expected = {True: answers[a], False: values[e], "E": "E"}[guards[b]]
                self.assertEqual(before, expected)
                differs = values[e] == "E" and guards[b] is True and answers[a] != "E"
                self.assertEqual(after, "E" if differs else expected)

    def test_two_exits(self):
        from linza._interpret import ContractError, execute, violated

        chapter = Path(__file__).resolve().parents[1] / "docs/python/language.md"
        section = chapter.read_text(encoding="utf-8").split("## Два выхода из блока", 1)[1]
        source = section.split("```linza\n", 1)[1].split("```")[0]
        python = section.split("```python\n", 1)[1].split("```")[0]
        original, revised = {}, {}
        exec(python, original)
        exec(python.replace("    audit = 12 // (x + 2)\n", ""), revised)
        doc = parse(source)
        check(doc)
        fn, = doc.nodes
        ns = {}
        exec(generate(doc), ns)
        for x in range(-16, 18):
            with self.subTest(x=x):
                env = {"x": x}
                admitted = violated(fn, "requires", env) is None
                self.assertEqual(admitted, x >= 0)
                if x == -2:
                    self.assertEqual(revised["ratio"](x), -3)
                elif x == 2:
                    with self.assertRaises(ZeroDivisionError):
                        revised["ratio"](x)
                else:
                    self.assertEqual(revised["ratio"](x), original["ratio"](x))
                if x in (-2, 2):
                    with self.assertRaises(ZeroDivisionError):
                        original["ratio"](x)
                    with self.assertRaises(ContractError):
                        execute(fn.children, env)
                else:
                    y = execute(fn.children, env)
                    self.assertEqual(original["ratio"](x), y)
                    self.assertEqual(y >= 0, x == 0 or x >= 3)
                    self.assertEqual(y == 0, x == 0 or x >= 15)
                if x < 0:
                    with self.assertRaises(ValueError):
                        ns["ratio"](x)
                elif x in (1, 2):
                    with self.assertRaises(AssertionError if x == 1 else ZeroDivisionError):
                        ns["ratio"](x)
                else:
                    self.assertEqual(ns["ratio"](x), y)

    def test_flat_expression(self):
        n = 1200
        prefix = HEADER.replace("-> int", "-> bool") + "  return False and ("
        source = prefix + "x - " * n + "-x == 0)"
        doc = parse(source)
        check(doc)
        expected = "(" * n + "x" + " - x)" * (n - 1) + " - (- x))"
        self.assertIn(f"return (False and ({expected} == 0))", zoom(doc, 2))
        for first, last, error in [
            ("x", "missing", "имя missing недоступно"),
            ("x", "True", "для - ожидается int"),
            ("True", "missing", "для - ожидается int"),
            ("left", "missing", "имя left недоступно"),
        ]:
            text = prefix + first + " - x" * n + " - " + last + " == 0)"
            with self.subTest(first=first, last=last), self.assertRaises(LinzaError) as err:
                check(parse(text))
            self.assertEqual((err.exception.line, err.exception.message), (4, error))

    def test_branch_bindings_and_soft_keywords(self):
        source = '''linza 1
module type "Выбор"
fn type(match: bool) -> int "Код"
  if match
    let case = False
  else
    let case = 0
  let case = 2
  return case'''
        ns = {}
        exec(generate(parse(source)), ns)
        for flag in (True, False):
            self.assertEqual(ns["type"](flag), 2)
        with self.assertRaises(TypeError):
            ns["type"](1)
        for replacement in ("", "  let case = case + 2\n"):
            with self.assertRaisesRegex(LinzaError, "имя case недоступно"):
                check(parse(source.replace("  let case = 2\n", replacement)))

    def test_scopes(self):
        check(parse(HEADER + '  step calc "Расчёт"\n    let y = x\n  return y'))
        for body in ["  return True", "  return x and True", "  requires result == x\n  return x",
                     "  uses Web.unknown\n  return x", "  return x\n  return x",
                     "  let x = 1\n  return x", "  if True\n    return x\n  else\n    let y = x",
                     "  if True\n    return x\n  else\n    let y = x\n  return y"]:
            with self.subTest(body=body), self.assertRaises(LinzaError):
                check(parse(HEADER + body))


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "sub/linza/shop.linza"
        self.path.parent.mkdir(parents=True)
        self.path.write_text(SHOP, encoding="utf-8")

    def test_layout(self):
        self.assertEqual(layout(self.root), [self.path])
        for name in ("bad.linza", "sub/linza/linza/shop.linza", "sub/linza/src/linza/shop.linza"):
            wrong = self.root / name
            wrong.parent.mkdir(exist_ok=True, parents=True)
            wrong.touch()
            with self.assertRaises(LinzaError):
                layout(self.root)
            wrong.unlink()
            if wrong.parent.name == "linza":
                wrong.parent.rmdir()

    def test_project_named_linza(self):
        root = self.root / "linza"
        model = root / "examples/linza/shop.linza"
        model.parent.mkdir(parents=True)
        model.touch()
        self.assertEqual(layout(root), [model])

    def test_zoom(self):
        doc = parse_file(self.path)
        self.assertIn("файл отсутствует", zoom(doc))
        doc.source.write_text("raise Exception()\ndef sale(x): return x", encoding="utf-8")
        self.assertNotIn("fn sale", zoom(doc, 0))
        self.assertIn("shop.py:2", zoom(doc))
        self.assertNotIn("return", zoom(doc, 3))
        deep = zoom(doc, 4, "sale")
        self.assertIn("return x", deep)
        self.assertNotIn("entity Order", deep)
        with self.assertRaises(LinzaError):
            zoom(doc, 4, "absent")

    def test_nested_focus_preserves_context(self):
        doc = parse(HEADER + """  if x < 0
    step stop "Отказать"
      return 0
  else
    step outer "Тариф"
      step choice "Цена"
        return x
""")
        check(doc)
        shallow = zoom(doc, 3, "sale.choice")
        self.assertIn("step outer", shallow)
        self.assertNotIn("step choice", shallow)
        view = zoom(doc, 5, "sale.choice")
        for token in ("if (x < 0)", "step stop", "else", "step outer", "step choice", "return x"):
            self.assertIn(token, view)
        self.assertNotIn("return 0", view)
        self.assertIn("return 0", zoom(doc, 5, "sale"))

    def test_generate_check(self):
        target = self.path.parent.parent / "shop.py"
        cmd = ["generate", str(self.path)]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(cmd), 0)
            self.assertEqual(main(cmd + ["--check"]), 1)
            self.assertFalse(target.exists())
            self.assertEqual(main(cmd + ["--write"]), 0)
            self.assertEqual(main(cmd + ["--check"]), 0)
            target.write_bytes(b"# changed")
            self.assertEqual(main(cmd + ["--check"]), 1)
            self.assertEqual(target.read_bytes(), b"# changed")

    def test_cli(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            for command in ("parse", "check", "zoom"):
                self.assertEqual(main([command, str(self.path)]), 0)
            with self.assertRaises(SystemExit):
                main(["verify", str(self.path), "--a"])
            self.path.write_bytes(b"linza 1\n\xff")
            self.assertEqual(main(["parse", str(self.path)]), 1)
            self.assertIn("shop.linza:2:", err.getvalue())
