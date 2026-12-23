"""Команды для отдельного документа plan 1."""
import json
from pathlib import Path

from .model import LinzaError
from .plan import parse_plan_file
from .plan_view import display, display_states, mermaid, read_evidence, read_json, state_diagram, view
from .states import evaluate
from .reach import analyze


def run(args):
    directory = args.path.is_dir()
    if directory and (args.command != "plan" or args.states or args.focus or args.evidence or args.format == "mermaid"):
        raise LinzaError(args.path, 1, "для этой команды укажите один файл плана")
    paths = sorted(args.path.rglob("*.plan")) if directory else [args.path]
    if not paths:
        raise LinzaError(args.path, 1, "нет файлов *.plan")
    root = getattr(args, "root", None) or (args.path if directory else Path.cwd())
    states = getattr(args, "states", None)
    if states and (args.depth is not None or args.focus or args.evidence):
        raise LinzaError(states, 1, "явные состояния проверяют весь верхний уровень без свидетельств")
    graphs = []
    names = {}
    for path in paths:
        plan = parse_plan_file(path)
        key = plan.root.name
        if key in names:
            raise LinzaError(path, plan.root.line, f"план {key} уже объявлен в {names[key]}")
        names[key] = path
        if args.command == "parse":
            print(f"{path}:{plan.root.line}: разобран план {key}")
            return 0
        result = analyze(plan, root)
        if args.command == "check":
            if not result.ok:
                issue = view(result, depth=0)["open"][-1]
                raise LinzaError(path, issue["line"], f'{issue["id"]} — не выведено: ' + ", ".join(issue["blockers"]))
            print(f"{path}:{plan.root.line}: цель достижима по модели, раскрытия проверены")
            return 0
        if states:
            world = evaluate(result, read_json(states), states)
            if args.format == "json":
                print(json.dumps(world, ensure_ascii=False, indent=2))
            else:
                print(state_diagram(world) if args.format == "mermaid" else display_states(world))
            return 0
        evidence = read_evidence(args.evidence, result) if args.evidence else {}
        graphs.append(view(result, args.depth, args.focus, evidence))
    if args.format == "json":
        print(json.dumps(graphs if directory else graphs[0], ensure_ascii=False, indent=2))
    elif args.format == "mermaid":
        print(mermaid(graphs[0]))
    else:
        print("\n\n".join(map(display, graphs)))
    return 0
