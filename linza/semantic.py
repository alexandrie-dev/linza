"""Статическая проверка модели до генерации или исполнения."""
import keyword

from .flow import check_flow
from .model import Document, LinzaError

_RESERVED = set(keyword.kwlist) | set("""
linza module entity field framework port fn uses requires ensures step let flow each source
int bool result
""".split())


def check(doc: Document) -> None:
    def fail(node, message):
        raise LinzaError(doc.path, node.line, message)

    def bind(node, name, scope, typ=None):
        if name in _RESERVED:
            fail(node, f"зарезервированное имя {name}")
        if name in scope:
            fail(node, f"повторное объявление {name}")
        scope[name] = typ

    def infer(node, expr, scope):
        # Сначала дети слева направо, затем их родитель. Длинная сумма
        # даёт глубокое дерево даже без единой пары скобок в тексте.
        pending = [(expr, False)]
        types = []
        while pending:
            item, visited = pending.pop()
            if item.args and not visited:
                pending.append((item, True))
                pending.extend((child, False) for child in reversed(item.args))
                continue
            start = len(types) - len(item.args)
            args = types[start:]
            del types[start:]
            types.append(infer_one(node, item, scope, args))
        return types[0]

    def infer_one(node, expr, scope, args):
        if expr.op in ("bool", "int"):
            return expr.op
        if expr.op == "name":
            if expr.value not in scope:
                fail(node, f"имя {expr.value} недоступно")
            return scope[expr.value]
        if expr.op in ("==", "!="):
            if args[0] != args[1]:
                fail(node, "для равенства нужны одинаковые типы")
            return "bool"
        expected = "bool" if expr.op in ("not", "and", "or") else "int"
        if any(t != expected for t in args):
            fail(node, f"для {expr.op} ожидается {expected}")
        return "bool" if expr.op in ("<", ">", "<=", ">=") else expected

    def body(nodes, scope, result, steps):
        returned = False
        for node in nodes:
            if returned:
                fail(node, "недостижимая строка после возврата")
            if node.kind == "uses":
                if node.name not in ports:
                    fail(node, f"неизвестный порт {node.name}")
                continue
            if node.kind == "step":
                bind(node, node.name, steps)
                returned = body(node.children, scope, result, steps)
                continue
            env = dict(scope, result=result) if node.kind == "ensures" else scope
            typ = infer(node, node.expr, env)
            if node.kind == "let":
                bind(node, node.name, scope, typ)
                continue
            expected = result if node.kind == "return" else "bool"
            if typ != expected:
                fail(node, f"для {node.kind} ожидается {expected}, получено {typ}")
            if node.kind == "return":
                returned = True
            elif node.kind == "if":
                left = body(node.children, scope.copy(), result, steps)
                right = body(node.otherwise, scope.copy(), result, steps)
                returned = left and right
        return returned

    bind(doc, doc.name, {})
    if doc.path.suffix == ".linza" and doc.path.stem != doc.name:
        fail(doc, f"имя модуля должно совпадать с именем файла {doc.path.stem}")
    descriptive = any(n.kind == "flow" for n in doc.nodes)
    if doc.filename and not descriptive:
        fail(doc, "source допустим в модуле flow")
    if descriptive and any(n.kind == "fn" for n in doc.nodes):
        fail(doc, "поместите исполняемые fn и сценарии flow в отдельные модули")
    names = {}
    ports = set()
    for node in doc.nodes:
        bind(node, node.name, names)
        if node.kind in ("entity", "framework"):
            members = {}
            for child in node.children:
                bind(child, child.name, members)
                if child.kind == "field" and child.type not in ("int", "bool") and not descriptive:
                    fail(child, "в вычислительной модели ожидается тип int или bool")
                if child.kind == "port":
                    ports.add(node.name + "." + child.name)
    for fn in doc.nodes:
        if fn.kind == "flow":
            check_flow(fn, ports, bind, fail)
        elif fn.kind == "fn":
            scope = {}
            for name, typ in fn.params:
                bind(fn, name, scope, typ)
            if not body(fn.children, scope, fn.type, {}):
                fail(fn, f"не все пути {fn.name} завершаются return")
