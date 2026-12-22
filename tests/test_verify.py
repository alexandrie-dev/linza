"""Независимые рукописные реализации в одноразовых каталогах."""

from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import unittest
from unittest.mock import patch

from linza.parser import parse_file
from linza.verify import verify


MODEL = """linza 1
module shop "Магазин"
fn discount(total: int) -> int "Скидка"
  requires total >= 0
  ensures result >= 0
  step choose "Тариф"
    if total >= 100
      return total // 10
    else
      return 0
"""
ROW = '{"fn":"shop.discount","args":[100],"expect":10}'
GOOD = "def discount(x): return (x // 10) * (x >= 100)"


class VerifyTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.model = self.root / "linza" / "shop.linza"
        self.model.parent.mkdir()
        self.source = self.root / "shop.py"
        self.spec = self.root / "spec.md"

    def prepare(self, code=GOOD, row=ROW, model=MODEL):
        self.model.write_text(model, encoding="utf-8")
        self.source.write_text(code, encoding="utf-8")
        self.spec.write_text(f"# Правило\n```linza-examples\n{row}\n```\n", encoding="utf-8")
        return parse_file(self.model)

    def test_without_consent(self):
        doc = self.prepare()
        with patch("linza._observe.subprocess.run") as run:
            report = verify(doc)
            run.assert_not_called()
        self.assertFalse(report.ok)
        self.assertIn("--allow-exec", report.format())

    def test_different_program_same_answers(self):
        report = verify(self.prepare(), allow_exec=True)
        self.assertTrue(report.ok, report.format())
        self.assertGreater(report.checked, 1)

    def test_wrong_boundary_passes_weak_postcondition(self):
        doc = self.prepare("def discount(x): return x // 10 if x > 100 else 0")
        report = verify(doc, allow_exec=True)
        self.assertFalse(report.ok)
        for part in ["spec.md:3", "100", "ожидалось 10", "получено 0"]:
            self.assertIn(part, report.format())

    def test_probe_finds_missing_boundary(self):
        doc = self.prepare("def discount(x): return 0", ROW.replace("100", "99").replace(":10}", ":0}"))
        report = verify(doc, allow_exec=True)
        self.assertFalse(report.ok)
        self.assertIn("проба", report.format())
        self.assertIn("100", report.format())

    def test_no_execution_for_invalid_model_or_example(self):
        for row, model, diagnostic in [
            (ROW.replace("100", "-1"), MODEL, "requires"),
            (ROW, MODEL.replace(">= 0\n  step", "< 0\n  step"), "ensures"),
            (ROW, MODEL.replace(">= 100", "> 100"), "spec.md ожидает"),
            (ROW.replace("100", "true"), MODEL, "аргументы"),
            (ROW.replace(":10}", ":true}"), MODEL, "expect"),
            ("", MODEL, "нет примеров"),
            ("{", MODEL, "JSON"),
            (ROW, MODEL.replace("return 0", "return 1 // total"), "строка"),
        ]:
            with self.subTest(diagnostic), patch("linza.verify.observe") as run:
                report = verify(self.prepare(row=row, model=model), allow_exec=True)
                self.assertFalse(report.ok)
                self.assertIn(diagnostic, report.format())
                run.assert_not_called()

    def test_failures_of_implementation(self):
        for body, message in [
            ("return -1", "ensures"), ("return False", "тип bool"),
            ("raise ValueError('нет')", "ValueError"), ("return None", "NoneType")
        ]:
            with self.subTest(body):
                report = verify(self.prepare("def discount(x): " + body), allow_exec=True)
                self.assertFalse(report.ok)
                self.assertIn(message, report.format())

    def test_timeout_is_inconclusive(self):
        doc = self.prepare()
        with patch("linza._observe.subprocess.run", side_effect=subprocess.TimeoutExpired("python", 3)):
            report = verify(doc, allow_exec=True)
        self.assertFalse(report.ok)
        self.assertIn("нет ответа", report.format())

    def test_missing_example_for_second_function(self):
        doc = self.prepare(model=MODEL + 'fn free() -> bool "Бесплатно"\n  return True\n')
        report = verify(doc, allow_exec=True)
        self.assertFalse(report.ok)
        self.assertIn("нет примеров для free", report.format())

    def test_static_error_before_any_call(self):
        doc = self.prepare(model=MODEL.replace("return 0", "return False"))
        with patch("linza.verify.observe") as run:
            report = verify(doc, allow_exec=True)
            run.assert_not_called()
        self.assertFalse(report.ok)
        self.assertIn("int", report.format())

    def test_short_circuit_floor_and_boolean(self):
        doc = self.prepare(
            "def f(x): return x == 0 or (-3 // x == -2 and -3 % x == 1)",
            '{"fn":"shop.f","args":[2],"expect":true}',
            """linza 1
module shop "Магазин"
fn f(x: int) -> bool "Проверка"
  let n = -3
  return not (x != 0) or (n // x == -2 and n % x == 1)
""")
        report = verify(doc, allow_exec=True)
        self.assertTrue(report.ok, report.format())

    def test_all_boolean_combinations_including_late_boundary(self):
        doc = self.prepare(
            "def f(a, b, c, d, e, f): return not (a and b and c and d and e and f)",
            '{"fn":"shop.f","args":[false,false,false,false,false,false],"expect":true}',
            """linza 1
module shop "Флаги"
fn f(a: bool, b: bool, c: bool, d: bool, e: bool, f: bool) -> bool "Флаги не влияют"
  return True
""")
        report = verify(doc, allow_exec=True)
        self.assertFalse(report.ok)
        self.assertEqual(report.checked, 63)
        self.assertIn("True, True, True, True, True, True", report.format())

    def test_every_integer_literal_supplies_neighbours(self):
        from linza._interpret import probes
        model = MODEL.replace("  step choose", "".join(
            f"  ensures result != {n} or result >= 0\n" for n in range(10, 91, 10)
        ) + "  step choose")
        fn = self.prepare(model=model).nodes[0]
        self.assertTrue({(99,), (100,), (101,), (-100,)} <= set(probes(fn)))

    def test_optional_timeout(self):
        doc = self.prepare()
        for value in (0, -5, float("nan")):
            with patch("linza.verify.observe") as run:
                self.assertFalse(verify(doc, allow_exec=True, timeout=value).ok)
                run.assert_not_called()
        with patch("linza.verify.observe", return_value=0) as run:
            verify(doc, allow_exec=True, timeout=1.5)
            self.assertEqual(run.call_args.kwargs["timeout"], 1.5)
            verify(doc, allow_exec=True)
            self.assertIsNone(run.call_args.kwargs["timeout"])
