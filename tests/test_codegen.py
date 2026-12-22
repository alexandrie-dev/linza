"""Проверки перевода на исполняемом Python и временных целях."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from linza.codegen import drift, generate
from linza.model import LinzaError
from linza.parser import parse, parse_file


MODEL = '''linza 1
module calc "Деление"
fn ratio(n: int, d: int, skip: bool) -> int "Округление вниз"
  requires skip or d != 0
  requires skip or n // d <= 10
  ensures not skip or result == 0
  ensures skip or result * d + n % d == n
  step choose "Выбор"
    if skip
      return 0
    else
      let q = n // d
      return q
'''


class Translation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.model = Path(tmp.name) / "linza/calc.linza"
        self.model.parent.mkdir()
        self.model.write_text(MODEL, encoding="utf-8")
        self.doc = parse_file(self.model)
        self.target = self.doc.source

    def test_run_and_trace(self):
        code = generate(self.doc, write=True)
        self.assertIn("# linza/calc.linza:8 step choose", code)
        self.assertIn("q = (n // d)  # linza/calc.linza:12", code)
        ratio = runpy.run_path(str(self.target))["ratio"]
        self.assertEqual(ratio(3, 0, True), 0)
        self.assertEqual(ratio(-7, 3, False), -3)
        self.assertEqual(ratio(7, -3, False), -3)
        with self.assertRaisesRegex(ValueError, "calc.linza:4 requires"):
            ratio(3, 0, False)
        with self.assertRaisesRegex(ValueError, "calc.linza:5 requires"):
            ratio(11, 1, False)
        for args in [(False, 1, True), (1, 2, 1), (2, 1.0, False)]:
            with self.assertRaises(TypeError):
                ratio(*args)

    def test_postconditions_on_both_paths_under_optimization(self):
        broken = MODEL.replace("return 0", "return 1").replace("return q", "return -q")
        code = generate(parse(broken))
        for flag, line in [(True, 6), (False, 7)]:
            proc = subprocess.run([sys.executable, "-I", "-O", "-c",
                                   code + f"ratio(4, 2, {flag})"],
                                  capture_output=True, text=True, timeout=10)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(f"AssertionError: linza/calc.linza:{line} ensures", proc.stderr)

    def test_names_and_prose(self):
        doc = parse(r'''linza 1
module calc "coding: ascii"
fn ValueError(type: int, TypeError: bool) -> bool "Функция\nraise Exception()"
  requires type > 0
  return TypeError and 2 // (type - 1) == 1
''')
        ns = {}
        exec(generate(doc), ns)
        fn = ns["ValueError"]
        self.assertIs(fn(1, False), False)
        self.assertIs(fn(3, True), True)
        with self.assertRaises(ZeroDivisionError):
            fn(1, True)
        with self.assertRaises(TypeError):
            fn(True, False)
        with self.assertRaises(ValueError):
            fn(0, False)

    def test_no_guessing(self):
        with self.assertRaisesRegex(LinzaError, "нет fn"):
            generate(parse('linza 1\nmodule calc "Расчёт"\nentity A "Вход"\n  field x: int "Число"'))
        with self.assertRaises(LinzaError):
            generate(parse(MODEL.replace("return q", "let x = q"), self.model), write=True)
        self.assertFalse(self.target.exists())

    def test_reproducibility_and_manual_changes(self):
        self.assertTrue(drift(self.doc))
        code = generate(self.doc)
        self.assertEqual(code, generate(parse(MODEL)))
        self.assertFalse(self.target.exists())
        generate(self.doc, write=True)
        self.assertFalse(drift(self.doc))
        identity = self.target.stat().st_ino
        generate(self.doc, write=True)
        self.assertEqual(self.target.stat().st_ino, identity)
        for data in [code.replace("\n", "\r\n").encode(), b"", b"raise Exception()", b"\xff"]:
            self.target.write_bytes(data)
            self.assertTrue(drift(self.doc))
            with self.assertRaisesRegex(LinzaError, "отличается"):
                generate(self.doc, write=True)
            self.assertEqual(self.target.read_bytes(), data)

    def test_deep_boolean_chain_preview_and_write(self):
        source = ('linza 1\nmodule calc "М"\nfn f(x: int) -> bool "Ф"\n'
                  '  return x == 0' + ' or False' * 1100 + ' or 6 // x == 2')
        self.model.write_text(source, encoding="utf-8")
        doc = parse_file(self.model)
        code = generate(doc)
        self.model.write_text(source.replace("x == 0", "x == 1"), encoding="utf-8")
        with self.assertRaisesRegex(LinzaError, "изменилась"):
            generate(doc, write=True)
        self.assertFalse(self.target.exists())
        self.model.write_text(source, encoding="utf-8")
        self.assertEqual(generate(doc, write=True), code)
        self.assertFalse(drift(doc))
        f = runpy.run_path(str(self.target))["f"]
        for x in (0, 1, 3, -3):
            self.assertIs(f(x), x == 0 or 6 // x == 2)

    def test_stale_model(self):
        self.model.write_text(MODEL.replace("10", "20"), encoding="utf-8")
        with self.assertRaisesRegex(LinzaError, "изменилась"):
            generate(self.doc, write=True)
        self.assertFalse(self.target.exists())

    def test_link(self):
        other = self.target.with_name("other.py")
        self.target.symlink_to(other)
        with self.assertRaises(LinzaError):
            generate(self.doc, write=True)
        self.assertFalse(other.exists())

    def test_concurrent_create(self):
        link = os.link

        def race(temp, target):
            target.write_bytes(b"manual")
            link(temp, target)

        with patch("linza.codegen.os.link", race), self.assertRaises(FileExistsError):
            generate(self.doc, write=True)
        self.assertEqual(self.target.read_bytes(), b"manual")
        self.assertEqual(set(self.target.parent.iterdir()), {self.target, self.model.parent})
