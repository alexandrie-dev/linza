"""Установка в чужой проект и проверка снимка без импорта проекта."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class Installation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = shutil.copytree(ROOT / "examples/shop", Path(temp.name) / "my project")
        self.model = Path("pricing/linza/discount.linza")
        self.source = self.project / "pricing/discount.py"

    def run_python(self, *args, success=True):
        result = subprocess.run([sys.executable, "-IB", *args], cwd=self.project,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0 if success else 1, result.stdout + result.stderr)
        return result.stdout if success else result.stderr

    def install(self, agent="codex", **kwargs):
        return self.run_python(ROOT / "install.py", "--agent", agent, ".", **kwargs)

    def test_clients(self):
        for agent, base in (("codex", ".agents"), ("claude", ".claude"), ("copilot", ".github")):
            with self.subTest(agent=agent):
                skill = self.project / base / "skills/linza"
                self.install(agent)
                for name in ("SKILL.md", "references/language.md", "references/sync.md"):
                    original = ROOT / "skills/linza" / name
                    self.assertEqual(original.read_bytes(), (skill / name).read_bytes())
                cli = skill / "scripts"
                self.run_python(cli, "generate", self.model, "--check")
                self.run_python(cli, "verify", self.model, "--allow-exec")
                (skill / "SKILL.md").write_text("local edit", encoding="utf-8")
                self.install(agent, success=False)
                self.assertEqual((skill / "SKILL.md").read_bytes(), b"local edit")

    def test_no_external_destination(self):
        outside = self.project.parent / "outside"
        outside.mkdir()
        (self.project / ".agents").symlink_to(outside, target_is_directory=True)
        self.install(success=False)
        self.assertEqual(list(outside.iterdir()), [])

    def test_snapshot(self):
        self.install()
        cli = Path(".agents/skills/linza/scripts")
        lock = self.project / "linza.lock"
        check = (cli, "snapshot", ".", "--check")
        self.run_python(*check, success=False)
        self.assertFalse(lock.exists())
        baseline = self.run_python(cli, "snapshot", ".")
        self.assertEqual(set(json.loads(baseline)), {
            "linza/checkout.linza", "checkout.py", "spec.md",
            self.model.as_posix(), "pricing/discount.py", "pricing/spec.md"})
        lock.write_bytes(baseline.encode())
        self.run_python(*check)
        for path in (self.source, self.project / self.model, self.project / "pricing/spec.md"):
            original = path.read_bytes()
            path.write_bytes(original + b"\n")
            self.assertIn(path.name, self.run_python(*check, success=False))
            self.assertEqual(lock.read_bytes(), baseline.encode())
            path.write_bytes(original)
        self.source.unlink()
        self.run_python(*check, success=False)
        (self.project / self.model).unlink()
        self.run_python(*check, success=False)
        (self.project / "linza/checkout.linza").unlink()
        self.run_python(cli, "snapshot", ".", success=False)

    def test_flow_uses_named_source_without_execution(self):
        self.install()
        cli = Path(".agents/skills/linza/scripts")
        model = self.project / "linza/send.linza"
        model.write_text('linza 1\nmodule send "Send"\nsource "handler.py"\n'
                         'flow send "Send"\n  step post "Post"\n  return "OK"\n', encoding="utf-8")
        handler = self.project / "handler.py"
        handler.write_text('open("ran", "w").close()\n', encoding="utf-8")
        baseline = self.run_python(cli, "snapshot", ".")
        self.assertIn("handler.py", json.loads(baseline))
        self.assertFalse((self.project / "ran").exists())
        (self.project / "linza.lock").write_bytes(baseline.encode())
        handler.write_bytes(b"")
        self.run_python(cli, "snapshot", ".", "--check", success=False)
