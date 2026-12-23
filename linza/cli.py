"""Команды python3 -m linza."""
import argparse
from pathlib import Path
import sys

from .layout import check_path, layout
from .model import LinzaError
from .parser import parse_file
from .zoom import zoom


def _options(argv):
    parser = argparse.ArgumentParser(prog="python3 -m linza", description="Модели Linza 1 и планы plan 1")
    commands = parser.add_subparsers(required=True, dest="command", title="Команды")
    for name, help_text in (
        ("layout", "проверить размещение моделей в проекте"),
        ("snapshot", "показать или сверить снимок моделей, исходников и spec.md"),
        ("plan", "построить и показать план достижения цели"),
        ("parse", "разобрать синтаксис"),
        ("check", "проверить модель кода или достижимость и раскрытия плана"),
        ("zoom", "раскрыть структуру модели"),
        ("generate", "показать код Python"),
        ("trace", "проверить порядок событий сценария flow"),
        ("verify", "сверить модель с примерами и при разрешении с кодом"),
    ):
        command = commands.add_parser(name, allow_abbrev=False, help=help_text, description=help_text)
        metavar = {"layout": "DIR", "snapshot": "DIR", "plan": "FILE|DIR"}.get(name, "FILE")
        command.add_argument("path", type=Path, metavar=metavar)
        if name in ("plan", "check", "zoom"):
            command.add_argument("--root", type=Path, help="корень проекта для ref в плане")
        if name in ("plan", "zoom"):
            command.add_argument("--format", choices=("text", "json", "mermaid"), default="text",
                                 help="представление плана")
            command.add_argument("--evidence", type=Path, help="JSON со свидетельствами для этой редакции плана")
        if name == "plan":
            command.add_argument("--states", type=Path, help="явный граф состояний и исходов действий в JSON")
            command.add_argument("--depth", type=int, help="глубина раскрытия, по умолчанию весь план")
            command.add_argument("--focus", help="раскрыть только ветвь выбранного узла")
        elif name == "snapshot":
            command.add_argument("--check", action="store_true", help="сравнить с DIR/linza.lock без записи")
        elif name == "zoom":
            command.add_argument("--depth", type=int, default=1, help="0 — модуль, 1 — объявления, далее вложенные строки")
            command.add_argument("--focus", help="имя объявления или объявление.шаг")
        elif name == "trace":
            command.add_argument("flow", help="имя сценария")
            command.add_argument("events", nargs="*", help="имена наблюдавшихся элементарных шагов по порядку")
        elif name == "generate":
            output = command.add_mutually_exclusive_group()
            output.add_argument("--check", action="store_true", help="сравнить байты с D/имя.py без записи")
            output.add_argument("--write", action="store_true", help="записать результат в D/имя.py")
        elif name == "verify":
            command.add_argument("--timeout", type=float, help="секунды на один вызов Python, по умолчанию без ограничения")
            command.add_argument("--allow-exec", action="store_true", help="разрешить исполнение доверенного кода проекта")
    args = parser.parse_args(argv)
    if (getattr(args, "depth", 0) or 0) < 0:
        parser.error("глубина должна быть неотрицательной")
    return args


def main(argv=None):
    args = _options(argv)
    try:
        if args.command == "layout":
            files = layout(args.path)
            print(f"Размещение проверено. Моделей — {len(files)}")
            return 0
        if args.command == "snapshot":
            from .snapshot import compare, snapshot
            current = snapshot(args.path)
            if args.check:
                compare(args.path, current)
                print("Файлы из снимка не менялись. Поведение не проверялось.")
            else:
                print(current, end="")
            return 0
        if args.command == "plan" or (args.path.suffix == ".plan" and args.command in ("parse", "check", "zoom")):
            from .plan_cli import run
            return run(args)
        if getattr(args, "format", "text") != "text" or getattr(args, "evidence", None) or getattr(args, "root", None):
            raise LinzaError(args.path, 1, "параметры плана требуют файл .plan")
        check_path(args.path)
        doc = parse_file(args.path)
        if args.command == "zoom":
            print(zoom(doc, args.depth, args.focus))
            return 0
        if args.command == "parse":
            print(f"{doc.path}:{doc.line}: разобран модуль {doc.name}")
            return 0

        from .semantic import check
        if args.command == "trace":
            from .flow import check_trace
            check_trace(doc, args.flow, args.events)
            print(f"{doc.path}: допустимый порядок событий {args.flow}. Условия и данные не проверялись.")
            return 0
        if args.command == "verify":
            from .verify import verify
            report = verify(doc, allow_exec=args.allow_exec, timeout=args.timeout)
            print(report.format())
            return 0 if report.ok else 1
        if args.command == "generate":
            from .codegen import drift, generate
            if args.check:
                if drift(doc):
                    raise LinzaError(doc.path, doc.line, f"файл {doc.source} отличается или отсутствует")
                print(f"{doc.source}:1: совпадает с результатом генерации")
                return 0
            print(generate(doc, write=args.write), end="")
            return 0
        check(doc)
        print(f"{doc.path}:{doc.line}: статическая проверка пройдена")
        return 0
    except LinzaError as error:
        print(error, file=sys.stderr)
    except OSError as error:
        print(f"{error.filename or args.path}:1: {error.strerror}", file=sys.stderr)
    except RecursionError:
        print(f"{args.path}:1: слишком глубокая вложенность", file=sys.stderr)
    return 1
