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

    def test_large_integer_observation_and_diagnostics(self):
        # The source contains only small literals. The result has 8193 digits.
        model = ('linza 1\nmodule shop "M"\nfn f(x: int) -> int "Scale"\n  let a0 = 10\n'
                 + "".join(f"  let a{i} = a{i - 1} * a{i - 1}\n" for i in range(1, 14))
                 + "  return x * a13\n")
        row = '{"fn":"shop.f","args":[0],"expect":0}'
        doc = self.prepare("def f(x): return x * 10**8192", row, model)
        report = verify(doc, allow_exec=True)
        self.assertTrue(report.ok, report.format())
        self.source.write_text("def f(x): return 0", encoding="utf-8")
        failure = verify(doc, allow_exec=True)
        self.assertFalse(failure.ok)
        self.assertEqual(failure.checked, 1)
        self.assertIn("f(1,)", failure.message)
        self.assertIn("получено 0", failure.message)
        self.assertIn("ожидалось", failure.message)

    def test_large_integer_arguments_keep_their_sort(self):
        from linza._observe import observe

        self.source.write_text(
            "def f(x, flag):\n"
            "    assert type(x) is int and type(flag) is bool\n"
            "    return -x if flag else x\n", encoding="utf-8")
        n = 10**8192
        for flag in (False, True):
            self.assertEqual(observe(self.source, "f", [-n, flag], allow_exec=True),
                             n if flag else -n)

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

    def test_example_mismatch_keeps_postcondition_diagnostic(self):
        for condition, diagnostic in [("result > 0", "нарушено ensures"),
                                      ("1 // result > 0", "строка 5, ensures")]:
            model = MODEL.replace(">= 100", "> 100").replace("result >= 0", condition)
            with self.subTest(condition), patch("linza.verify.observe") as run:
                report = verify(self.prepare(model=model), allow_exec=True)
                self.assertFalse(report.ok)
                self.assertIn("spec.md ожидает 10, Linza вернула 0", report.format())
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

    def test_result_type_identity_before_json(self):
        model = '''linza 1
module shop "Магазин"
fn f() -> int "Единица"
  return 1
'''
        row = '{"fn":"shop.f","args":[],"expect":1}'
        for comparison in ("return True", "raise RuntimeError()"):
            code = f'''class M(type):
    def __eq__(self, other):
        {comparison}
class N(int, metaclass=M):
    pass
def f():
    return N(1)
'''
            with self.subTest(comparison):
                report = verify(self.prepare(code, row, model), allow_exec=True)
                self.assertFalse(report.ok)
                self.assertEqual(report.checked, 0)
                self.assertIn("тип ответа N", report.format())

    def test_deep_expression_separates_evaluation_and_literal_order(self):
        from linza._interpret import probes
        model = 'linza 1\nmodule shop "М"\nfn f(x: int) -> bool "Ноль"\n  return '
        row = '{"fn":"shop.f","args":[0],"expect":true}'
        code = "def f(x): return x == 0"
        for expression, order in [
            ("x == 0" + " or False" * 1100, [0, 1, -1]),
            ("x == 0" + " or False" * 1100 + " or (False and 7 // 0 == 4)",
             [0, 1, -1, 7, 6, 8, -7, -8, -6, 4, 3, 5, -4, -5, -3]),
            ("x" + " - 1" * 1100 + " == -1100", [0, 1, -1, 2, -2, 1100, 1099, 1101,
                                                   -1100, -1101, -1099]),
        ]:
            with self.subTest(tail=expression[-32:]):
                doc = self.prepare(code, row, model + expression + "\n")
                self.assertEqual(list(probes(doc.nodes[0])), [(x,) for x in order])
                report = verify(doc, allow_exec=True)
                self.assertTrue(report.ok, report.format())
                self.assertEqual(report.checked, len(order))

    def test_early_return_and_call_domain(self):
        from linza._interpret import execute, violated
        chapter = Path(__file__).resolve().parents[1] / "docs/python/contracts.md"
        model = chapter.read_text(encoding="utf-8").split("## Возврат до деления")[1]
        model = model.split("```linza\n")[1].split("```")[0]
        row = '{"fn":"shop.share","args":[0],"expect":0}'
        code = "def share(x): return divmod(12, x)[0] if x else 0"
        doc = self.prepare(code, row, model)
        fn = doc.nodes[0]
        for x in range(-13, 14):
            env = dict(x=x)
            y = execute(fn.children, env.copy())
            self.assertEqual(y <= 3, x <= 0 or x >= 4)
            allowed = violated(fn, "requires", env) is None
            valid = violated(fn, "ensures", dict(env, result=y)) is None
            self.assertEqual(allowed and valid and y <= 3, x in {0, *range(4, 11)})
        report = verify(self.prepare(code, row, model), allow_exec=True)
        self.assertTrue(report.ok, report.format())
        mutant = model.replace("  step guard", "  let q = 12 // x\n  step guard").replace(
            "return 12 // x", "return q")
        with patch("linza.verify.observe") as run:
            report = verify(self.prepare(code, row, mutant), allow_exec=True)
            self.assertFalse(report.ok)
            self.assertIn("spec.md:3 share(0,)", report.format())
            self.assertIn("let", report.format())
            run.assert_not_called()

    def test_empty_domain_and_impossible_guarantee(self):
        for pre, diagnostic in [("False", "нарушает requires"), ("True", "нарушено ensures")]:
            model = MODEL.replace("requires total >= 0", "requires " + pre).replace(
                "ensures result >= 0", "ensures result != result")
            with self.subTest(pre), patch("linza.verify.observe") as run:
                report = verify(self.prepare(model=model), allow_exec=True)
                self.assertFalse(report.ok)
                self.assertIn(diagnostic, report.format())
                run.assert_not_called()

    def test_stdout_is_not_a_return_channel(self):
        model = 'linza 1\nmodule shop "М"\nfn f() -> int "Единица"\n  return 1\n'
        row = '{"fn":"shop.f","args":[],"expect":1}'
        prefix = "import os\ndef f(): os.write(1, b'[true,1]')"
        for end, ok in [("return 1", True), ("return 2", False), ("os._exit(0)", False)]:
            with self.subTest(end):
                doc = self.prepare(prefix + "; " + end, row, model)
                report = verify(doc, allow_exec=True)
                self.assertEqual(report.ok, ok, report.format())
                self.assertEqual(report.checked, int(ok))
                if end == "return 2":
                    self.assertIn("получено 2", report.format())
                if end == "os._exit(0)":
                    self.assertIn("сбой обмена", report.format())

    def test_timeout_is_inconclusive(self):
        doc = self.prepare()
        with patch("linza._observe.subprocess.run", side_effect=subprocess.TimeoutExpired("python", 3)):
            report = verify(doc, allow_exec=True)
        self.assertFalse(report.ok)
        self.assertIn("нет ответа", report.format())

    def test_process_timeout_out_of_platform_range(self):
        doc = self.prepare()
        with patch("linza._observe.subprocess.run", side_effect=OverflowError("timestamp too large")):
            report = verify(doc, timeout=1e30, allow_exec=True)
        self.assertFalse(report.ok)
        self.assertEqual(report.checked, 0)
        self.assertIn("числовой предел наблюдателя", report.format())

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
        # Ошибка действительно запрошенного соседа должна остаться видимой.
        doc = self.prepare("def f():\n    from pkgutil import n\n    return n", row, model)
        report = verify(doc, allow_exec=True)
        self.assertFalse(report.ok)
        self.assertIn("вызов: RuntimeError: unrequested", report.format())
        sibling.write_text("n = 1", encoding="utf-8")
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

    def test_same_probe_set_different_first_mismatch(self):
        from linza._interpret import probes
        row = '{"fn":"shop.f","args":[0],"expect":0}'
        mutant = "def f(x): return x + (x in (3, 7))"
        for first, second in [(3, 7), (7, 3)]:
            model = f'''linza 1
module shop "Магазин"
fn f(x: int) -> int "Тождество"
  ensures True or result == {first} or result == {second}
  return x
'''
            doc = self.prepare(mutant, row, model)
            domain = set(range(-4, 5)) | {6, 7, 8, -6, -7, -8}
            self.assertEqual(set(probes(doc.nodes[0])), {(n,) for n in domain})
            report = verify(doc, allow_exec=True)
            self.assertFalse(report.ok)
            self.assertEqual(report.checked, 3)
            self.assertIn(f"проба f({first},)", report.format())

    def test_factor_order_changes_first_plan_error_before_any_call(self):
        from linza._interpret import execute, probes
        row = '{"fn":"shop.f","args":[0,0],"expect":false}'
        for first, second in [(4, 9), (9, 4)]:
            model = f'''linza 1
module shop "Магазин"
fn f(x: int, y: int) -> bool "Проверка частного"
  return 1 // ((x - {first}) * (x - {second})) == 1
'''
            doc = self.prepare("def f(x, y): return False", row, model)
            domain = set(range(-5, 6)) | {-10, -9, -8, 8, 9, 10}
            self.assertEqual(set(probes(doc.nodes[0])), {(x, y) for x in domain for y in domain})
            with self.subTest(first), patch("linza.verify.observe") as run, \
                    patch("linza.verify.execute", wraps=execute) as body:
                report = verify(doc, allow_exec=True)
                self.assertFalse(report.ok)
                self.assertIn(f"проба f({first}, 0)", report.format())
                self.assertIn("строка 4, return", report.format())
                self.assertEqual(body.call_count, 5 * 17 + 1)
                self.assertEqual(report.checked, 0)
                run.assert_not_called()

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
