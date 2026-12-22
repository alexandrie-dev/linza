import contextlib
import io
from itertools import product
from pathlib import Path
import tempfile
import unittest

from linza import parse, parse_file, LinzaError
from linza.cli import main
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
