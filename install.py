"""Install the Linza skill and its matching CLI in one project."""
import argparse
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parent
LOCATIONS = {"codex": ".agents", "claude": ".claude", "copilot": ".github"}


def install(project, agent):
    if not project.is_dir():
        raise ValueError(f"Expected an existing project directory: {project}")
    dest = project / LOCATIONS[agent] / "skills" / "linza"
    for parent in (dest.parent.parent, dest.parent):
        if parent.is_symlink():
            raise ValueError(f"Refusing to install through a symlink: {parent}")
    if dest.exists() or dest.is_symlink():
        raise ValueError(f"Already present, compare before updating: {dest}")
    dest.mkdir(parents=True)
    try:
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
        shutil.copytree(ROOT / "skills/linza", dest, dirs_exist_ok=True, ignore=ignore)
        scripts = dest / "scripts"
        shutil.copytree(ROOT / "linza", scripts / "linza", ignore=ignore)
        (scripts / "__main__.py").write_text(
            "from linza.cli import main\n\nraise SystemExit(main())\n", encoding="utf-8")
    except BaseException:
        shutil.rmtree(dest)
        raise
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("project", type=Path)
    parser.add_argument("--agent", required=True, choices=LOCATIONS)
    args = parser.parse_args()
    if sys.version_info < (3, 10):
        parser.error("Python 3.10+ required")
    try:
        print(install(args.project.resolve(), args.agent))
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
