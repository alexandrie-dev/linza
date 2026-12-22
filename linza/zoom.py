"""Обзор по уровням дерева модели, с координатами определений Python."""
import ast
import json

from .model import LinzaError


_BREAKS = {ord(c): f"\\u{ord(c):04x}" for c in "\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029"}


def _definitions(path):
    try:
        tree = ast.parse(path.read_bytes(), filename=str(path))
    except FileNotFoundError:
        return {}, "файл отсутствует"
    except (OSError, SyntaxError, ValueError, RecursionError):
        return {}, "не удалось прочитать определения"
    definitions = {}
    for item in tree.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            definitions.setdefault(item.name, []).append(item.lineno)
    return definitions, ""


def _expression(expr):
    parts = []
    pending = [expr]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            parts.append(item)
        elif not item.args:
            parts.append(str(item.value))
        elif len(item.args) == 1:
            pending.extend((")", item.args[0], f"({item.op} "))
        else:
            left, right = item.args
            pending.extend((")", right, f" {item.op} ", left, "("))
    return "".join(parts)


def _label(node):
    label = node.kind
    if node.name:
        label += " " + node.name
    if node.kind == "fn":
        params = ", ".join(f"{n}: {t}" for n, t in node.params)
        label += f"({params}) -> {node.type}"
    elif node.type:
        label += ": " + node.type
    if node.text:
        label += " " + json.dumps(node.text, ensure_ascii=False)
    if node.expr:
        label += (" = " if node.kind == "let" else " ") + _expression(node.expr)
    return label


def zoom(doc, depth=1, focus=None):
    owner, dot, step = (focus or "").partition(".")
    nodes = [node for node in doc.nodes if focus is None or node.name == owner]
    if not nodes:
        raise LinzaError(doc.path, doc.line, f"нет объявления {focus!r}")
    # При точечном раскрытии сохраняем условия на пути к шагу и
    # заголовки соседних блоков. Внутренности соседей остаются свёрнутыми.
    path = set()
    targets = []

    def locate(items, ancestors):
        for item in items:
            if item.kind == "step" and item.name == step:
                path.update(ancestors)
                targets.append(item.line)
            locate(item.children, ancestors + [item.line])
            locate(item.otherwise, ancestors + [item.line])

    if dot:
        locate(nodes, [])
        if len(targets) != 1:
            raise LinzaError(doc.path, doc.line, f"ожидается один шаг {focus!r}")

    if doc.source.suffix == ".py":
        definitions, status = _definitions(doc.source)
    else:
        definitions, status = {}, "ссылка на файл" if doc.source.is_file() else "файл отсутствует"
    title = json.dumps(doc.text, ensure_ascii=False)
    link = str(doc.source) + (f" ({status})" if status else "")
    lines = [f'module {doc.name} {title} [{doc.path}:{doc.line}] → {link}']

    def show(items, level, inside=False):
        indent = "  " * level
        for node in items:
            row = f"{indent}{_label(node)} [{doc.path}:{node.line}]"
            if node.kind in ("fn", "flow") and not status:
                found = definitions.get(node.name, [])
                if len(found) == 1:
                    row += f" → {doc.source}:{found[0]}"
                else:
                    row += " → нет однозначного определения"
            selected = inside or node.line in targets
            expand = (level < depth and
                      (not dot or selected or node.line in path))
            if not expand and node.children:
                row += " …"
            lines.append(row)
            if expand:
                show(node.children, level + 1, selected)
                if node.otherwise:
                    lines.append(indent + "else")
                    show(node.otherwise, level + 1, selected)

    if depth:
        show(nodes, 1)
    # str.splitlines() учитывает также разделители Unicode. Они могут
    # попасть и в описание JSON, и в имя файла из source.
    return "\n".join(row.translate(_BREAKS) for row in lines)
