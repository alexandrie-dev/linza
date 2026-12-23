"""Plan 1. Дерево владения и связи между фактами и действиями."""
from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath

from .layout import check_path
from .model import LinzaError
from .parser import NAME, _Reader, parse, read_text
from .semantic import check


_RESERVED = {"plan", "fact", "start", "goal", "action", "need", "give", "ref"}


@dataclass
class Item:
    name: str
    kind: str
    line: int
    text: str
    owner: str | None = None
    # Для корня need и give означают start и goal. Значения — номера строк.
    need: dict[str, int] = field(default_factory=dict)
    give: dict[str, int] = field(default_factory=dict)
    refs: dict[tuple[str, str], int] = field(default_factory=dict)
    facts: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)


@dataclass
class Plan:
    path: Path
    root: Item
    items: dict[str, Item]
    digest: str


def parse_plan(text, path=Path("<input>")):
    reader = _Reader(text, path)
    reader.take(0)
    if reader.kind != "plan" or reader.rest != "1":
        raise reader.error("ожидается plan 1")
    reader.take(0)
    if reader.kind != "plan":
        raise reader.error('ожидается plan имя "описание"')

    def declaration(owner=None):
        node = reader.named()
        if node.name in _RESERVED:
            raise reader.error(f"зарезервированное имя {node.name}")
        return Item(node.name, node.kind, node.line, node.text, owner)

    root = declaration()
    items = {}
    stack = [root]
    while reader.rows:
        indent = reader.rows[-1][1]
        while len(stack) > 1 and indent < 2 * (len(stack) - 1):
            stack.pop()
        reader.take(2 * (len(stack) - 1))
        parent = stack[-1]
        kind = reader.kind
        if kind in ("fact", "action"):
            child = declaration(None if parent is root else parent.name)
            if child.name in items:
                raise reader.error(f"повторное объявление {child.name}, первое в строке {items[child.name].line}")
            items[child.name] = child
            if kind == "action":
                parent.actions.append(child.name)
                stack.append(child)
            else:
                parent.facts.append(child.name)
            continue

        if kind == "ref" and parent is not root:
            raw, fn = reader.match(rf'(".*") +({NAME})', '"путь" функция')
            key = (reader.description(raw), fn)
            links = parent.refs
        elif kind in (("start", "goal") if parent is root else ("need", "give")):
            key, = reader.match(rf"({NAME})", "имя факта")
            links = parent.need if kind in ("start", "need") else parent.give
        else:
            raise reader.error(f"недопустимая строка {kind!r} в {parent.kind}")
        if key in links:
            raise reader.error(f"повтор {kind}, первая связь в строке {links[key]}")
        links[key] = reader.line
    return Plan(reader.path, root, items, sha256(text.encode()).hexdigest())


def parse_plan_file(path):
    return parse_plan(read_text(path), path)


def _resolved(path):
    try:
        return path.resolve()
    except RuntimeError:
        raise LinzaError(path, 1, "зацикленная символьная ссылка") from None


def _path(root, name, plan, line):
    if (any(part in ("", ".", "..") for part in name.split("/")) or
            "\\" in name or PureWindowsPath(name).drive or any(ord(c) < 32 for c in name)):
        raise LinzaError(plan.path, line, f"ожидается путь от корня проекта, получен {name!r}")
    path = root / name
    if not _resolved(path).is_relative_to(root):
        raise LinzaError(plan.path, line, f"путь выходит за корень проекта {name}")
    return path


def validate(plan: Plan, root: Path):
    """Проверить все блоки, включая невыбранные способы. Вернуть снимок и координаты fn."""
    root = _resolved(root)
    if not root.is_dir():
        raise LinzaError(root, 1, "ожидается каталог проекта")
    files = {}
    targets = {}

    def record(path):
        if not _resolved(path).is_relative_to(root) or path.is_symlink():
            raise LinzaError(path, 1, "файл снимка должен находиться внутри проекта без символьной ссылки")
        key = path.relative_to(root).as_posix()
        if key not in files:
            if path.exists() and not path.is_file():
                raise LinzaError(path, 1, "ожидается обычный файл")
            files[key] = sha256(path.read_bytes()).hexdigest() if path.exists() else None

    record(root / "spec.md")
    directory = _resolved(plan.path).parent
    if directory.is_relative_to(root):
        record(directory / "spec.md")
    modules = {}
    for item in [plan.root, *plan.items.values()]:
        if item.kind == "fact":
            continue
        top = item is plan.root
        if not item.give:
            raise LinzaError(plan.path, item.line, "укажите goal" if top else f"действию {item.name} нужен give")
        if not top and item.facts and not item.actions:
            raise LinzaError(plan.path, item.line, f"в раскрытии {item.name} нет действий")
        parent = plan.items[item.owner] if item.owner else plan.root
        for direction, links in (("need", item.need), ("give", item.give)):
            for name, line in links.items():
                fact = plan.items.get(name)
                if not fact or fact.kind != "fact":
                    raise LinzaError(plan.path, line, f"ожидается объявленный факт {name}")
                if fact.owner != item.owner and (parent is plan.root or name not in getattr(parent, direction)):
                    raise LinzaError(plan.path, line, f"{direction} {name} выходит за границу {parent.name}")
        for (name, fn), line in item.refs.items():
            if name not in modules:
                path = _path(root, name, plan, line)
                check_path(path)
                if not path.is_file():
                    raise LinzaError(plan.path, line, f"не найден модуль {name}")
                text = read_text(path)
                doc = parse(text, path)
                check(doc)
                modules[name] = {node.name: node.line for node in doc.nodes if node.kind == "fn"}
                files[name] = sha256(text.encode()).hexdigest()
                record(doc.source)
                record(doc.source.with_name("spec.md"))
            if fn not in modules[name]:
                raise LinzaError(plan.path, line, f"в {name} нет fn {fn}")
            targets[name, fn] = modules[name][fn]
    revision = sha256(json.dumps([plan.digest, files], sort_keys=True).encode()).hexdigest()
    return revision, targets
