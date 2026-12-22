"""Детерминированный перевод проверенного дерева Linza 1 в Python 3."""
from dataclasses import fields, is_dataclass
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile

from .layout import check_path
from .model import Document, Expr, LinzaError
from .parser import parse_file
from .semantic import check


# В последней попытке учитываем приоритеты Python и сторону потомка.
_NOT = 3
_COMPARE = 4
_BINARY_PRIORITY = {
    "or": 1, "and": 2,
    **dict.fromkeys(("==", "!=", "<", ">", "<=", ">="), _COMPARE),
    "+": 5, "-": 5, "*": 6, "//": 6, "%": 6,
}


def _expr(expr: Expr, style: str, minimum=0) -> str:
    """Печать в порядке текста. Стек хранит строки и ещё не раскрытые узлы."""
    parts = []
    pending = [(expr, minimum)]
    while pending:
        task = pending.pop()
        if isinstance(task, str):
            parts.append(task)
            continue
        node, threshold = task
        if not node.args:
            parts.append(str(node.value))
            continue
        unary = len(node.args) == 1
        if unary:
            priority = _NOT if node.op == "not" else 7
        else:
            priority = _BINARY_PRIORITY[node.op]

        # В режиме left порог задаётся только левому потомку
        # и разрешает снять скобки лишь при равном приоритете.
        wrap = priority < threshold if style == "precedence" else (
            style == "full" or priority != threshold)
        if wrap:
            parts.append("(")
            pending.append(")")
        if unary:
            parts.append("not " if node.op == "not" else "-")
            pending.append((node.args[0], priority if style == "precedence" else 0))
        else:
            left, right = node.args
            if style == "precedence":
                lo = priority + (priority == _COMPARE)
                hi = priority + 1
            else:
                lo = priority if priority != _COMPARE else 0
                hi = 0
            pending.extend(((right, hi), f" {node.op} ", (left, lo)))
    return "".join(parts)


def _render(doc, style="full"):
    def expression(node):
        guard = node.kind in ("requires", "ensures")
        return _expr(node.expr, style, _NOT if guard and style == "precedence" else 0)

    lines = ["# Linza 1 — Python 3", "import builtins as _py"]

    def ref(node):
        return f"linza/{doc.name}.linza:{node.line}"

    def note(node, indent=""):
        label = f"{node.kind} {node.name}"
        if node.type:
            label += f": {node.type}"
        if node.text:
            label += f" {node.text!r}"
        lines.append(f"{indent}# {ref(node)} {label}")

    def guard(node, indent):
        error = "ValueError" if node.kind == "requires" else "AssertionError"
        lines.append(f"{indent}if not {expression(node)}:  # {ref(node)}")
        lines.append(f'{indent}    raise _py.{error}("{ref(node)} {node.kind}")')

    def body(nodes, post, indent):
        for node in nodes:
            mark = f"  # {ref(node)}"
            if node.kind == "requires":
                guard(node, indent)
            elif node.kind == "ensures":
                continue  # переносим ко всем выходам
            elif node.kind == "uses":
                note(node, indent)
            elif node.kind == "step":
                note(node, indent)
                body(node.children, post, indent)
            elif node.kind == "let":
                lines.append(f"{indent}{node.name} = {expression(node)}{mark}")
            elif node.kind == "if":
                lines.append(f"{indent}if {expression(node)}:{mark}")
                body(node.children, post, indent + "    ")
                lines.append(f"{indent}else:{mark}")
                body(node.otherwise, post, indent + "    ")
            elif node.kind == "return":
                lines.append(f"{indent}result = {expression(node)}{mark}")
                for condition in post:
                    guard(condition, indent)
                lines.append(f"{indent}return result{mark}")
            else:
                raise LinzaError(doc.path, node.line, f"нет перевода {node.kind}")

    lines.append(f"# {ref(doc)} module {doc.name} {doc.text!r}")
    if not any(n.kind == "fn" for n in doc.nodes):
        raise LinzaError(doc.path, doc.line, "нет fn с формальным поведением для перевода")
    for node in doc.nodes:
        lines.extend(["", ""])
        note(node)
        if node.kind in ("entity", "framework"):
            for member in node.children:
                note(member)
            continue
        if node.kind != "fn":
            raise LinzaError(doc.path, node.line, f"нет перевода {node.kind}")
        params = ", ".join(f"{name}: {typ}" for name, typ in node.params)
        lines.append(f"def {node.name}({params}) -> {node.type}:")
        for name, typ in node.params:
            lines.append(f"    if _py.type({name}) is not {typ}:")
            lines.append(f'        raise _py.TypeError("{ref(node)} {name}: ожидается {typ}")')
        body(node.children, [n for n in node.children if n.kind == "ensures"], "    ")
    code = "\n".join(lines) + "\n"
    try:
        compile(code, doc.name + ".py", "exec", dont_inherit=True)
    except SyntaxError:
        # Полная расстановка скобок может превысить предел вложенности
        # парсера Python. Сохраняем байты всех уже переводимых моделей.
        if style == "full":
            return _render(doc, "left")
        if style == "left":
            return _render(doc, "precedence")
        raise
    return code


def _read(path: Path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise LinzaError(path, 1, "цель должна быть обычным файлом без символьной ссылки")
    return path.read_bytes()


def _publish(path, data):
    current = _read(path)
    if current == data:
        return
    if current is not None:
        raise LinzaError(path, 1, "цель отличается, запись отменена. Сравните с generate без --write")
    # Публикуем готовый файл без замены даже при одновременном создании цели.
    with NamedTemporaryFile(dir=path.parent) as temp:
        temp.write(data)
        temp.flush()
        os.link(temp.name, path)


def _same_tree(doc, current):
    # Рекурсивное равенство dataclass может исчерпать стек на длинном or.
    pending = [(doc, current)]
    while pending:
        left, right = pending.pop()
        if type(left) is not type(right):
            return False
        if is_dataclass(left):
            pending.extend((getattr(left, f.name), getattr(right, f.name))
                           for f in fields(left) if f.compare)
        elif isinstance(left, (list, tuple)):
            if len(left) != len(right):
                return False
            pending.extend(zip(left, right))
        elif left != right:
            return False
    return True


def generate(doc: Document, write=False) -> str:
    """Принимает дерево из parser. По умолчанию возвращает только текст."""
    check(doc)
    try:
        code = _render(doc)
    except LinzaError:
        raise
    except (SyntaxError, ValueError, RecursionError, OverflowError) as exc:
        raise LinzaError(doc.path, doc.line, f"перевод в Python невозможен ({exc})") from exc
    if write:
        check_path(doc.path)
        if not _same_tree(doc, parse_file(doc.path)):
            raise LinzaError(doc.path, doc.line, "модель изменилась, повторите просмотр")
        _publish(doc.source, code.encode("utf-8"))
    return code


def drift(doc: Document) -> bool:
    """Отсутствие цели или побайтовое расхождение. Цель не исполняется."""
    check_path(doc.path)
    return generate(doc).encode("utf-8") != _read(doc.source)
