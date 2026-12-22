"""Два уровня каталогов, перенос навыка и сверка на реальной кассе."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SHOP = ROOT / "examples/shop"


class ShopWorkflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.shop = shutil.copytree(SHOP, Path(temp.name) / "shop")
        self.discount = self.shop / "pricing/linza/discount.linza"

    def cli(self, *args, success=True):
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "linza", *args], cwd=ROOT,
            capture_output=True, text=True, timeout=60,
        )
        output = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 0 if success else 1, output)
        return output

    def test_zoom_and_generate(self):
        self.cli("layout", self.shop)
        overview = self.cli("zoom", self.discount, "--depth", "1")
        self.assertIn("fn discount", overview)
        self.assertNotIn("step choose", overview)
        detail = self.cli("zoom", self.discount, "--focus", "discount", "--depth", "4")
        self.assertIn("step choose", detail)
        self.assertIn("return 0", detail)
        self.assertEqual(overview, self.cli("zoom", self.discount, "--depth", "1"))
        for model in (self.shop / "linza/checkout.linza", self.discount):
            source = model.parent.parent / (model.stem + ".py")
            expected = source.read_bytes()
            source.unlink()
            self.cli("check", model)
            self.cli("generate", model)
            self.assertFalse(source.exists())
            self.cli("generate", model, "--write")
            self.assertEqual(expected, source.read_bytes())
            self.cli("generate", model, "--check")
            self.cli("verify", model, "--allow-exec")

    def test_hidden_tariff_change(self):
        before = self.cli("zoom", self.discount)
        args = ("zoom", self.discount, "--depth", "4", "--focus", "discount.choose")
        full = self.cli(*args)
        model = self.discount.read_text(encoding="utf-8")
        self.assertIn("if total >= 100", model)
        self.discount.write_text(model.replace("if total >=", "if total >"), encoding="utf-8")
        self.assertEqual(self.cli("zoom", self.discount), before)
        self.assertNotEqual(self.cli(*args), full)
        self.cli("check", self.discount)
        failure = self.cli("verify", self.discount, "--allow-exec", success=False)
        self.assertIn("100", failure)
        self.assertIn("spec.md ожидает 10, Linza вернула 0", failure)
        self.assertIn("нарушено ensures, строка 5", failure)
        self.assertIn("Успешных вызовов Python: 0", failure)
        from linza import parse_file
        from linza._interpret import violated
        fn, = parse_file(self.discount).nodes
        self.assertEqual(violated(fn, "ensures", {"total": 100, "result": 0}), 5)

    def test_client_argument(self):
        from examples.shop.checkout import payable
        from examples.shop.pricing.discount import discount

        table = (self.shop / "spec.md").read_text(encoding="utf-8")
        cases = [tuple(map(int, row.strip("|").split("|")))
                 for row in table.splitlines() if row.startswith("| ") and row[2].isdigit()]
        self.assertEqual([t for t, _, _ in cases], [0, 99, 100, 109, 110])
        for total, saving, price in cases:
            self.assertEqual((discount(total), payable(total, discount(total))), (saving, price))
            self.assertEqual(payable(total, discount(total + 1)) != price, total in (99, 109))
        differences = {t: payable(t, discount(t)) - payable(t, discount(t + 1))
                       for t in range(501)}
        self.assertEqual({t: d for t, d in differences.items() if d},
                         {99: 10, **dict.fromkeys(range(109, 501, 10), 1)})

    def test_purchase(self):
        from examples.shop.checkout import payable
        from examples.shop.pricing.discount import discount

        for total, saving, price in [(0, 0, 0), (99, 0, 99), (100, 10, 90),
                                     (109, 10, 99), (110, 11, 99)]:
            with self.subTest(total=total):
                actual = discount(total)
                self.assertEqual((actual, payable(total, actual)), (saving, price))

    def test_discount_contract_and_checkout(self):
        from examples.shop.checkout import payable
        from examples.shop.pricing.discount import discount
        from linza import parse_file
        from linza._interpret import execute, violated
        from linza.semantic import check

        rates = parse_file(self.discount)
        cash = parse_file(self.shop / "linza/checkout.linza")
        check(rates)
        check(cash)
        rate, = rates.nodes
        checkout = next(node for node in cash.nodes if node.name == "payable")
        # Независимый счётчик полных десятков, без // и %.
        tens = 0
        next_ten = 10
        for total in range(121):
            if total == next_ten:
                tens += 1
                next_ten += 10
            expected = 0 if total < 100 else tens
            with self.subTest(total=total):
                env = {"total": total}
                self.assertIsNone(violated(rate, "requires", env))
                allowed = [r for r in range(-1, 122)
                           if violated(rate, "ensures", dict(env, result=r)) is None]
                self.assertEqual(allowed, [expected])
                self.assertEqual(execute(rate.children, env.copy()), expected)
                saving = discount(total)
                self.assertEqual(saving, expected)
                args = dict(env, saving=saving)
                self.assertIsNone(violated(checkout, "requires", args))
                self.assertEqual(execute(checkout.children, args), total - expected)
                self.assertEqual(payable(total, saving), total - expected)

    def test_existing_code(self):
        source = self.shop / "pricing/discount.py"
        source.write_text("def discount(total):\n    return 0 if total < 100 else total // 10\n",
                          encoding="utf-8")
        self.cli("verify", self.discount, "--allow-exec")
        original = source.read_bytes()
        self.cli("generate", self.discount, "--check", success=False)
        self.cli("generate", self.discount, "--write", success=False)
        self.assertEqual(source.read_bytes(), original)
        source.write_text(source.read_text(encoding="utf-8").replace("< 100", "<= 100"),
                          encoding="utf-8")
        failure = self.cli("verify", self.discount, "--allow-exec", success=False)
        self.assertIn("100", failure)
        self.assertIn("discount", failure)

        # Отдельный сценарий в копии. Владелец правила исключил равенство.
        source.write_bytes(original)
        spec = self.shop / "pricing/spec.md"
        spec.write_text(
            'Скидка только свыше 100 копеек.\n\n```linza-examples\n'
            '{"fn":"discount.discount","args":[100],"expect":0}\n'
            '{"fn":"discount.discount","args":[101],"expect":10}\n```\n',
            encoding="utf-8")
        revised = self.discount.read_text(encoding="utf-8").replace(
            "total < 100", "total <= 100").replace("total >= 100", "total > 100")
        self.discount.write_text(revised, encoding="utf-8")
        self.cli("check", self.discount)
        self.cli("verify", self.discount, "--allow-exec", success=False)
        source.write_bytes(original.replace(b"< 100", b"<= 100"))
        self.cli("verify", self.discount, "--allow-exec")

    def test_portable_reference(self):
        dest = shutil.copytree(ROOT / "skills/linza", self.shop / ".agents/skills/linza")
        reference = (dest / "references/language.md").read_text(encoding="utf-8")
        model = reference.split("```linza\n", 1)[1].split("```", 1)[0]
        cases = reference.split("```linza-examples\n", 1)[1].split("```", 1)[0]
        self.discount.write_text(model, encoding="utf-8")
        (self.shop / "pricing/spec.md").write_text(
            "```linza-examples\n" + cases + "```\n", encoding="utf-8")
        self.cli("verify", self.discount, "--allow-exec")
