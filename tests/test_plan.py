"""Plan 1, от исходного документа до независимой проверки маршрута."""
import itertools
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from linza.model import LinzaError
from linza.plan import parse_plan, parse_plan_file
from linza.plan_view import mermaid, read_evidence, read_json, view
from linza.reach import analyze
from linza.states import evaluate


ROOT = Path(__file__).resolve().parents[1]
PLANS = ROOT / "examples/plans"
HEADER = 'plan 1\nplan demo "План"\n'
BASIC = HEADER + 'fact x "Есть X"\nfact y "Готово"\nstart x\ngoal y\n'
SHOP = (PLANS / "shop.plan").read_text(encoding="utf-8")


def solve(text):
    return analyze(parse_plan(text), ROOT)


class Plans(unittest.TestCase):
    def test_examples_are_the_design_documents(self):
        for file in ("notation", "product", "README"):
            doc = (ROOT / f"docs/plan/{file}.md").read_text(encoding="utf-8")
            blocks = re.findall(r"```text\n(plan 1\n.*?)\n```", doc, re.S)
            self.assertTrue(blocks)
            for block in blocks:
                plan = parse_plan(block)
                self.assertEqual((PLANS / (plan.root.name + ".plan")).read_text(encoding="utf-8"), block + "\n")
                self.assertTrue(analyze(plan, ROOT).ok)

    def test_projection(self):
        analysis = solve(SHOP)
        full = view(analysis)
        short = view(analysis, depth=0)
        roles = {n["id"]: n["role"] for n in full["nodes"] if n["kind"] == "fact"}
        self.assertEqual(roles["shop.price"], "main")
        self.assertEqual(roles["shop.cash"], "auxiliary")
        self.assertEqual(full["route"], ["shop.agree", "shop.check_rate", "shop.check_cash", "shop.purchase"])
        self.assertEqual(short["route"], ["shop.agree", "shop.quote"])
        self.assertEqual(next(n for n in short["nodes"] if n["id"] == "shop.quote")["descendants"], 3)
        self.assertEqual(len(short["edges"]), 4)
        self.assertEqual(len(full["edges"]), 10)
        self.assertFalse(any("shop.quote" in edge.values() for edge in full["edges"]))
        self.assertEqual(short["revision"], full["revision"])
        self.assertIn("subgraph n_shop__quote", mermaid(full))
        self.assertNotIn("subgraph", mermaid(short))
        discount = next(n for n in full["nodes"] if n["id"] == "shop.check_rate")
        self.assertEqual(discount["refs"][0]["line"], 3)
        self.assertEqual(short, view(analysis, depth=0))
        with self.assertRaises(LinzaError):
            view(analysis, focus="unknown")

    def test_no_bypass_even_when_collapsed(self):
        broken = re.sub("  action check_cash.*?(?=  action purchase)", "", SHOP, flags=re.S)
        result = solve(broken)
        self.assertFalse(result.ok)
        for depth in (0, 1, 2):
            graph = view(result, depth)
            self.assertFalse(graph["reachable"])
            self.assertEqual(graph["route"], [])
            self.assertIn("shop.cash", graph["open"][-1]["blockers"])
        alternative = broken + 'action other "Альтернатива"\n  give price\n'
        graph = view(solve(alternative))
        self.assertFalse(graph["ok"])
        self.assertTrue(graph["reachable"])
        self.assertEqual(graph["route"], ["shop.other"])

    def test_cycles_and_order(self):
        cycle = BASIC + ('fact z "Z"\naction b "B"\n  need z\n  give y\n'
                         'action a "A"\n  need y\n  give z\n')
        self.assertFalse(solve(cycle).ok)
        graph = view(solve(cycle + 'action seed "Seed"\n  give z\n'))
        self.assertEqual(graph["route"], ["demo.seed", "demo.b"])
        self.assertEqual(view(solve(cycle + 'start y\n'))["route"], [])
        self.assertTrue(solve(BASIC + 'start y\n').ok)
        self.assertFalse(solve(BASIC).ok)

    def test_multigoal_forward_links_and_comments(self):
        source = (HEADER + '# начало\ngoal x\ngoal y\naction make "Сделать"\n'
                  '  give x\n  give y\nfact x "X"\nfact y "Y"\n')
        self.assertEqual(view(solve(source.replace("\n", "\r\n")))["route"], ["demo.make"])
        self.assertFalse(solve(source.replace("  give y\n", "")).ok)

    def test_invalid_inputs(self):
        for wrong in (
            'plan 2\nplan demo "P"', HEADER, HEADER + 'fact plan "P"',
            HEADER + 'fact x ""', HEADER + r'fact x "\ud800"', BASIC + 'fact x "again"',
            BASIC + 'start x', BASIC + 'goal z', BASIC + 'need y', BASIC + '  give y',
            BASIC + 'action a "A"\n   give y', BASIC + 'action a "A"\n  give a',
            BASIC + 'action a "A"\n  need x', BASIC + 'action a "A"\n  give y\n  give y',
            BASIC + 'action a "A"\n  give y\n  fact t "T"', BASIC + 'action a "A"\n\tgive y',
            BASIC + 'action a "A"\n  give y\n  action b "B"\n    need x\n    give y',
            BASIC + 'action a "A"\n  give y\n  action b "B"\n    give x',
            BASIC + 'action a "A"\n  fact t "T"\n  give y\n  action b "B"\n    give y\ngoal t',
            BASIC + 'action a "A"\n  give y\n  action b "B"\n    need y\n    give y',
        ):
            with self.subTest(wrong=wrong), self.assertRaises(LinzaError):
                solve(wrong)

    def test_nested_focus_and_sibling(self):
        branch = ('action a "A"\n  need x\n  give y\n'
                  '  action b "B"\n    need x\n    give y\n'
                  '    action c "C"\n      need x\n      give y\n')
        second = branch.replace("action a", "action aa").replace("action b", "action bb").replace("action c", "action cc")
        result = solve(BASIC + branch + second)
        self.assertEqual(view(result, depth=1)["route"], ["demo.b"])
        graph = view(result, focus="demo.b")
        self.assertEqual(graph["route"], ["demo.c"])
        self.assertNotIn("demo.bb", [n["id"] for n in graph["nodes"]])
        self.assertEqual(view(result, 0, "b")["route"], ["demo.b"])

    def test_deep_refinement_has_no_language_depth_cap(self):
        text = BASIC + "".join("  " * i + f'action a{i} "A"\n' + "  " * (i+1) + "give y\n" for i in range(1100))
        self.assertEqual(view(solve(text))["route"], ["demo.a1099"])

    def test_mermaid_keeps_labels_inside_nodes(self):
        label = 'a"]\nclick n href "x"<br>%%'
        graph = view(solve(BASIC + "action build " + json.dumps(label) + "\n  give y"))
        diagram = mermaid(graph)
        self.assertNotIn("<br>", diagram)
        self.assertNotIn("\nclick", diagram)
        self.assertNotIn("%%", diagram)
        self.assertEqual(graph["nodes"][-1]["label"], label)

    def test_all_small_dependency_graphs(self):
        # Сравниваем с перебором всех достижимых состояний для двух фактов.
        subsets = [set(), {"x"}, {"y"}, {"x", "y"}]
        actions = list(itertools.product(subsets, subsets[1:]))
        for pair in itertools.product(actions, repeat=2):
            for start in subsets:
                text = BASIC.replace("start x\n", "") + "".join("start " + f + "\n" for f in start)
                for i, (reads, writes) in enumerate(pair):
                    text += f'action a{i} "test"\n'
                    text += "".join("  need " + f + "\n" for f in reads)
                    text += "".join("  give " + f + "\n" for f in writes)
                graph = view(solve(text))
                states = [start]
                for state in states:
                    for reads, writes in pair:
                        if reads <= state and state | writes not in states:
                            states.append(state | writes)
                self.assertEqual(graph["reachable"], any("y" in s for s in states))
                actual = start.copy()
                for key in graph["route"]:
                    reads, writes = pair[int(key[-1])]
                    self.assertLessEqual(reads, actual)
                    actual.update(writes)
                self.assertEqual("y" in actual, graph["reachable"])


class Project(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copytree(ROOT / "examples/shop", self.root / "examples/shop")
        self.path = self.root / "shop.plan"
        self.path.write_text(SHOP, encoding="utf-8")
        self.model = self.root / "examples/shop/linza/checkout.linza"

    def test_ref(self):
        for name in ("../linza/test.linza", "/tmp/linza/a.linza", "a//linza/b.linza",
                     "a/./linza/b.linza", "C:/linza/test.linza", "examples/shop/linza/missing.linza"):
            wrong = SHOP.replace("examples/shop/linza/checkout.linza", name)
            with self.subTest(name=name), self.assertRaises(LinzaError):
                analyze(parse_plan(wrong), self.root)
        for name in ("Register", "Order", "wrong"):
            with self.assertRaises(LinzaError):
                analyze(parse_plan(SHOP.replace(" payable", " " + name)), self.root)
        self.model.write_text('linza 1\nmodule checkout "C"\nfn payable() -> int "P"\n  return False\n')
        with self.assertRaisesRegex(LinzaError, "int"):
            analyze(parse_plan_file(self.path), self.root)

    def test_outside_root(self):
        (self.root / "out").symlink_to(ROOT / "examples")
        wrong = SHOP.replace("examples/shop/linza/checkout.linza", "out/shop/linza/checkout.linza")
        with self.assertRaisesRegex(LinzaError, "корень"):
            analyze(parse_plan(wrong), self.root)

    def test_evidence_tracks_plan_module_spec_source(self):
        def current():
            return analyze(parse_plan_file(self.path), self.root)

        path = self.root / "observations.json"
        actions = {"shop.quote": "Акт от 1 мая"}
        path.write_text(json.dumps(dict(revision=current().revision, actions=actions)))
        evidence = read_evidence(path, current())
        graph = view(current(), depth=0, evidence=evidence)
        self.assertEqual(graph["nodes"][-1]["evidence"], actions["shop.quote"])
        for f in (self.path, self.model, self.model.parent.parent / "spec.md", self.model.parent.parent / "checkout.py"):
            with self.subTest(f=f):
                before = f.read_bytes()
                f.write_bytes(before + b"\n")
                with self.assertRaisesRegex(LinzaError, "редакции"):
                    read_evidence(path, current())
                f.write_bytes(before)
        path.write_text('{"actions": {}, "actions": {}}')
        with self.assertRaisesRegex(LinzaError, "повтор"):
            read_evidence(path, current())

    def test_cli_and_install(self):
        def command(*args, code=0):
            r = subprocess.run([sys.executable, "-IB", *args], cwd=self.root, capture_output=True, text=True)
            self.assertEqual(r.returncode, code, r.stdout + r.stderr)
            return r.stderr if code else r.stdout

        command(ROOT / "install.py", "--agent", "codex", ".")
        cli = self.root / ".agents/skills/linza/scripts"
        command(cli, "parse", self.path)
        command(cli, "check", self.path)
        short = command(cli, "zoom", self.path, "--depth", "0")
        self.assertIn("скрыто действий 3", short)
        self.assertIn("subgraph", command(cli, "plan", self.path, "--format", "mermaid"))
        self.assertEqual(len(json.loads(command(cli, "plan", ".", "--format", "json"))), 1)
        self.assertFalse(json.loads(command(cli, "plan", PLANS / "proof.plan", "--format", "json",
                                            "--states", PLANS / "proof.states.json"))["guaranteed"])
        (self.root / "duplicate.plan").write_text(SHOP)
        self.assertIn("уже объявлен", command(cli, "plan", ".", code=1))
        self.path.write_text(re.sub("  action check_cash.*?(?=  action purchase)", "", SHOP, flags=re.S))
        self.assertIn("shop.cash", command(cli, "check", self.path, code=1))
        self.assertIn("shop.cash", command(cli, "plan", self.path, "--depth", "0"))
        self.path.write_bytes(b"plan 1\n\xff")
        self.assertIn(":2:", command(cli, "parse", self.path, code=1))


class StateSpace(unittest.TestCase):
    def test_resource_consumption_and_already_done(self):
        plan = solve(BASIC + 'action make "Make"\n  need x\n  give y\n')
        world = dict(start="s", states={"s": dict(facts=["x"], post={"make": ["t"]}),
                                       "t": dict(facts=["y"], post={})})
        answer = evaluate(plan, world)
        self.assertEqual(answer["deviations"][0]["missing"], ["x"])
        self.assertEqual(answer["worst"], 1)
        plan = solve(BASIC + 'start y\n')
        world = dict(start="s", states={"s": dict(facts=["x", "y"], post={})})
        answer = evaluate(plan, world)
        self.assertEqual(answer["worst"], 0)
        self.assertEqual(answer["route"], [])

    def test_refusal(self):
        plan = analyze(parse_plan_file(PLANS / "proof.plan"), ROOT)
        world = read_json(PLANS / "proof.states.json")
        answer = evaluate(plan, world)
        self.assertTrue(answer["reachable"])
        self.assertFalse(answer["guaranteed"])
        self.assertEqual(answer["deviations"][0]["missing"], ["approved"])
        post = world["states"]["Ожидание"]["post"]
        post["ask"] = ["Согласие", "Ожидание"]
        self.assertFalse(evaluate(plan, world)["guaranteed"])
        post["ask"] = ["Согласие"]
        self.assertEqual(evaluate(plan, world)["worst"], 1)
        post["ask"] = []
        self.assertFalse(evaluate(plan, world)["reachable"])

    def test_malformed_graph(self):
        result = solve(BASIC + 'action a "A"\n  need x\n  give y\n')
        for fact, action, targets in [("z", "a", []), ("x", "z", []), ("x", "a", ["bad"]),
                                      ("x", "a", ["s", "s"]), ("x", "a", "s"), ("y", "a", ["s"])]:
            data = dict(start="s", states={"s": dict(facts=[fact], post={action: targets})})
            with self.assertRaises(LinzaError):
                evaluate(result, data)

    def test_all_three_state_games(self):
        # Одна цель, две нецелевые позиции, два управляемых действия.
        result = solve(BASIC + 'action a "A"\n  give y\naction b "B"\n  give y\n')
        subsets = [[s for i, s in enumerate("stg") if mask & (1 << i)] for mask in range(8)]
        for a, b, c, d in itertools.product(subsets, repeat=4):
            states = {"s": dict(facts=["x"], post=dict(a=a, b=b)),
                      "t": dict(facts=["x"], post=dict(a=c, b=d)),
                      "g": dict(facts=["x", "y"], post={})}
            answer = evaluate(result, dict(start="s", states=states))
            possible = "g" in a+b or ("t" in a+b and "g" in c+d)
            direct = ["g"] in (a, b)
            indirect = any("s" not in move and "t" in move for move in (a, b)) and ["g"] in (c, d)
            self.assertEqual(answer["reachable"], possible)
            self.assertEqual(answer["worst"], 1 if direct else 2 if indirect else None)
            if answer["guaranteed"]:
                move = states["s"]["post"][answer["strategy"]["s"]]
                self.assertTrue(move)
                self.assertNotIn("s", move)
                if "t" in move:
                    self.assertEqual(states["t"]["post"][answer["strategy"]["t"]], ["g"])
