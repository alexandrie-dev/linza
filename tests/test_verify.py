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

    def test_sibling_pkgutil_is_loaded_only_on_request(self):
        model = '''linza 1
module shop "Магазин"
fn f() -> int "Значение"
  return 1
'''
        row = '{"fn":"shop.f","args":[],"expect":1}'
        sibling = self.root / "pkgutil.py"
        sibling.write_text("raise RuntimeError('unrequested')", encoding="utf-8")
        (self.root / "helper.py").write_text("n = 1", encoding="utf-8")
        doc = self.prepare("from helper import n\ndef f(): return n", row, model)
        report = verify(doc, allow_exec=True)
        self.assertTrue(report.ok, report.format())
        sibling.write_text("n = 1", encoding="utf-8")
        doc = self.prepare("def f():\n    from pkgutil import n\n    return n", row, model)
        report = verify(doc, allow_exec=True)
        self.assertTrue(report.ok, report.format())

    def test_same_exception_in_different_phases(self):
        for code, phase in [
            ("raise ValueError()", "загрузка"),
            ("def discount(x): raise ValueError()", "вызов"),
            ("pass", "поиск функции"),
        ]:
            with self.subTest(phase):
                report = verify(self.prepare(code), allow_exec=True)
                self.assertFalse(report.ok)
                self.assertEqual(report.checked, 0)
                self.assertIn(phase + ":", report.format())

    def test_equivalent_conditions_change_probes(self):
        from linza._interpret import probes
        model = '''linza 1
module shop "Магазин"
fn f(x: int) -> int "Тождество"
  return x
'''
        row = '{"fn":"shop.f","args":[0],"expect":0}'
        mutant = "def f(x): return x + (x == -4)"
        extended = model.replace("  return", "  ensures True or result == 3\n  return")
        for version, domain, ok in [
            (model, {0, 1, -1}, True),
            (extended, set(range(-4, 5)), False),
        ]:
            doc = self.prepare(mutant, row, version)
            self.assertEqual(set(probes(doc.nodes[0])), {(n,) for n in domain})
            report = verify(doc, allow_exec=True)
            self.assertEqual(report.ok, ok, report.format())
            if not ok:
                self.assertIn("проба f(-4,)", report.format())
                self.assertIn("получено -3", report.format())
            fixed = row + '\n{"fn":"shop.f","args":[-4],"expect":-4}'
            report = verify(self.prepare(mutant, fixed, version), allow_exec=True)
            self.assertFalse(report.ok)
            self.assertIn("spec.md:4", report.format())

    def test_false_precondition_skips_probe_but_error_blocks_all_calls(self):
        guarded = MODEL.replace("  requires total >= 0",
                                "  requires total != 0\n  requires 100 // total >= 0")
        report = verify(self.prepare(model=guarded), allow_exec=True)
        self.assertTrue(report.ok, report.format())
        for model, row, message in [
            (guarded, ROW.replace("[100]", "[0]"), "пример нарушает requires"),
            (guarded.replace("  requires total != 0\n", ""), ROW, "проба discount(0,)"),
        ]:
            with self.subTest(message), patch("linza.verify.observe") as run:
                report = verify(self.prepare(model=model, row=row), allow_exec=True)
                run.assert_not_called()
                self.assertFalse(report.ok)
                self.assertIn(message, report.format())

    def test_finite_integer_interval_can_hide_interior_mutation(self):
        model = '''linza 1
module shop "Магазин"
fn f(x: int) -> int "Тождество"
  requires 0 <= x and x <= 10
  return x
'''
        row = '{"fn":"shop.f","args":[0],"expect":0}'
        mutant = "def f(x): return x + (x == 5)"
        report = verify(self.prepare(mutant, row, model), allow_exec=True)
        self.assertTrue(report.ok, report.format())
        self.assertEqual(report.checked, 4)
        exhaustive = "\n".join(
            f'{{"fn":"shop.f","args":[{x}],"expect":{x}}}' for x in range(11)
        )
        report = verify(self.prepare(mutant, exhaustive, model), allow_exec=True)
        self.assertFalse(report.ok)
        self.assertEqual(report.checked, 5)
        self.assertIn("ожидалось 5", report.format())
        self.assertIn("получено 6", report.format())

    def test_reordering_requires_changes_outcome_with_identical_candidates(self):
        from linza._interpret import probes
        row = '{"fn":"shop.discount","args":[1],"expect":0}'
        guards = ("total != 0", "10 // total > 1")
        candidates = []
        with patch("linza.verify.observe") as run:
            for order, message in [(guards, "согласованы на 2 входах"),
                                   (guards[::-1], "проба discount(0,)")]:
                model = MODEL.replace("total >= 0", "\n  requires ".join(order))
                doc = self.prepare(row=row, model=model)
                candidates.append(set(probes(doc.nodes[0])))
                report = verify(doc)
                self.assertIn(message, report.format())
            run.assert_not_called()
        self.assertEqual(*candidates)
        self.assertEqual(candidates[0] & {(n,) for n in range(1, 6)}, {(1,), (2,)})
        self.assertIn("строка 4, requires", report.format())
