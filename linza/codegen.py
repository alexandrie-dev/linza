"""Детерминированный перевод проверенного дерева Linza 1 в Python 3."""
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile

from .layout import check_path
from .model import Document, Expr, LinzaError
from .parser import parse_file
from .semantic import check


# Только эти группы допускают снятие скобок слева без цепочки сравнений.
_LEFT_GROUPS = (("+", "-"), ("*", "//", "%"), ("and",), ("or",))


def _expr(expr: Expr, compact=False, parent=None) -> str:
    if expr.op in ("int", "bool", "name"):
        return str(expr.value)
    if len(expr.args) == 1 and expr.op in ("not", "-"):
        prefix = "not " if expr.op == "not" else "-"
        return f"({prefix}{_expr(expr.args[0], compact)})"
    if expr.op in ("+", "-", "*", "//", "%", "and", "or", "==", "!=", "<", ">", "<=", ">="):
        left, right = expr.args
        value = f"{_expr(left, compact, expr.op)} {expr.op} {_expr(right, compact)}"
        if compact and any(parent in group and expr.op in group for group in _LEFT_GROUPS):
            return value
        return f"({value})"
    raise ValueError(f"неподдерживаемая операция {expr.op}")


def _render(doc, compact=False):
    def expression(node):
        return _expr(node.expr, compact)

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
        if compact:
            raise
        return _render(doc, compact=True)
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
        if parse_file(doc.path) != doc:
            raise LinzaError(doc.path, doc.line, "модель изменилась, повторите просмотр")
        _publish(doc.source, code.encode("utf-8"))
    return code


def drift(doc: Document) -> bool:
    """Отсутствие цели или побайтовое расхождение. Цель не исполняется."""
    check_path(doc.path)
    return generate(doc).encode("utf-8") != _read(doc.source)
