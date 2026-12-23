"""Представления одного анализа. Глубина меняет вид, не вычисленные результаты."""
import json

from .model import LinzaError
from .parser import read_text
from .reach import Analysis


def read_json(path):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise LinzaError(path, 1, f"повтор ключа {key!r}")
            obj[key] = value
        return obj

    try:
        data = json.loads(read_text(path), object_pairs_hook=unique)
        json.dumps(data, ensure_ascii=False).encode()
        return data
    except json.JSONDecodeError as error:
        raise LinzaError(path, error.lineno, "ожидается JSON") from None
    except LinzaError:
        raise
    except ValueError:
        raise LinzaError(path, 1, "некорректное значение JSON") from None


def read_evidence(path, analysis):
    """Внешние заявления о выполнении. На достижимость в модели они не влияют."""
    data = read_json(path)
    if not isinstance(data, dict) or set(data) != {"revision", "actions"} or not isinstance(data["actions"], dict):
        raise LinzaError(path, 1, "ожидаются revision и объект actions")
    if data["revision"] != analysis.revision:
        raise LinzaError(path, 1, "свидетельство относится к другой редакции")
    allowed = {analysis.plan.root.name + "." + i.name for i in analysis.plan.items.values() if i.kind == "action"}
    for key, text in data["actions"].items():
        if key not in allowed or not isinstance(text, str) or not text.strip():
            raise LinzaError(path, 1, f"ожидаются ключ действия и непустое свидетельство, получено {key!r}")
    return data["actions"]


def view(analysis: Analysis, depth=None, focus=None, evidence=None):
    plan = analysis.plan
    items, root, blocks = plan.items, plan.root, analysis.blocks
    prefix = root.name + "."
    if depth is not None and depth < 0:
        raise LinzaError(plan.path, root.line, "глубина должна быть неотрицательной")
    branch = set()
    if focus is not None:
        focus = focus.removeprefix(prefix)
        if focus not in items:
            raise LinzaError(plan.path, root.line, f"неизвестный узел {focus}")
        owner = items[focus].owner
        while owner:
            branch.add(owner)
            owner = items[owner].owner

    counts = {None: 0}
    problems = []
    for item in reversed(items.values()):
        if item.kind == "action":
            counts[item.owner] = counts.get(item.owner, 0) + 1 + counts.get(item.name, 0)
    for name, result in reversed(blocks.items()):
        if result.missing:
            block = items[name] if name else root
            problems.append(dict(id=prefix + name if name else root.name, line=block.line,
                                 missing=[prefix + f for f in result.missing],
                                 blockers=[prefix + f for f in result.blockers]))

    # При focus глубина отсчитывается от выбранного узла. Его предки открыты.
    levels = {None: 0 if focus else depth}
    nodes, edges = [], []
    # Роли для всей выбранной ветви, включая детали вне видимого среза.
    selected = set(blocks[None].route)
    supporting = set()
    for name, item in items.items():
        if name in selected:
            supporting.update(item.need)
            if name in blocks:
                selected.update(blocks[name].route)

    for name, item in items.items():
        parent = item.owner
        if parent not in levels:
            continue
        key = prefix + name
        node = dict(id=key, owner=prefix + parent if parent else None, line=item.line,
                    kind=item.kind, label=item.text, focus=name == focus)
        nodes.append(node)
        context = blocks[parent]
        if item.kind == "fact":
            role = "main" if name in root.give else "auxiliary" if name in supporting else None
            node.update(start=name in root.need, goal=name in root.give, role=role, reachable=name in context.known)
            continue

        level = depth if name == focus else levels[parent]
        expand = name in blocks and (name in branch or level is None or level > 0)
        needs = [prefix + f for f in item.need]
        gives = [prefix + f for f in item.give]
        missing = [prefix + f for f in item.need if f not in context.known]
        result = blocks.get(name)
        refinement = ("open" if result.missing else "valid") if result else "leaf"
        node.update(need=needs, give=gives, blocked_by=missing, refinement=refinement,
                    expanded=expand, descendants=counts.get(name, 0), selected=name in selected,
                    evidence=(evidence or {}).get(key),
                    refs=[dict(path=file, fn=fn, line=analysis.targets[file, fn]) for file, fn in item.refs])
        if expand:
            levels[name] = 0 if name in branch else (None if level is None else level - 1)
        else:
            edges.extend(dict(source=f, target=key, kind="need") for f in needs)
            edges.extend(dict(source=key, target=f, kind="give") for f in gives)

    # Подставляем только видимые способы в маршрут, в порядке исполнения.
    route = []
    pending = list(reversed(blocks[None].route))
    while pending:
        name = pending.pop()
        if name in levels:
            pending.extend(reversed(blocks[name].route))
        else:
            route.append(prefix + name)
    return dict(plan=root.name, label=root.text, revision=analysis.revision,
                reachable=not blocks[None].missing, ok=analysis.ok,
                route=route, open=problems, nodes=nodes, edges=edges)


def _line(text):
    return json.dumps(text, ensure_ascii=False)[1:-1].replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def display(graph):
    prefix = graph["plan"] + "."

    def names(keys):
        return ", ".join(key.removeprefix(prefix) for key in keys) or "∅"

    lines = [f'{graph["plan"]} · {_line(graph["label"])}']
    if graph["reachable"]:
        route = " → ".join(k.removeprefix(prefix) for k in graph["route"])
        lines.append("Цель достижима по модели. " + (route or "Цель задана на старте."))
    else:
        lines.append("Цель открыта.")
    for issue in graph["open"]:
        lines.append(f'  {issue["id"]}:{issue["line"]} — не выведено: {", ".join(issue["blockers"])}')
    indents = {None: ""}
    for node in graph["nodes"]:
        indent = indents[node["owner"]]
        key = node["id"]
        indents[key] = indent + "  "
        label = f'{node["kind"]} {key.removeprefix(prefix)} · {_line(node["label"])}'
        if node["kind"] == "fact":
            marks = [m for m in ("start", "goal") if node[m]]
            if node["role"] == "auxiliary":
                marks.append("вспомогательный")
            if not node["reachable"]:
                marks.append("нет вывода")
            if marks:
                label += " [" + ", ".join(marks) + "]"
        else:
            label += f' ({names(node["need"])} → {names(node["give"])})'
            if node["refinement"] != "leaf":
                label += " · " + ("раскрытие проверено" if node["refinement"] == "valid" else "ошибка раскрытия")
                if not node["expanded"]:
                    label += f' · скрыто действий {node["descendants"]}'
            if node["blocked_by"]:
                label += " · не хватает " + names(node["blocked_by"])
            label += " · " + ("свидетельство: " + _line(node["evidence"]) if node["evidence"] else "без свидетельства")
        lines.append(indent + ("▶ " if node["focus"] else "") + label)
        for ref in node.get("refs", []):
            lines.append(indent + f'  ↳ {ref["path"]}:{ref["line"]} fn {ref["fn"]}')
    return "\n".join(lines)


def _label(text):
    # Не даём содержимому описаний образовать директиву, HTML или новую строку.
    return "".join(c if c.isalnum() or c in " .,?!+_-·→" else f"#{ord(c)};"
                   for c in " ".join(text.split()))


def mermaid(graph):
    """Раскрытое действие — рамка без собственного обходного ребра."""
    lines = ["flowchart LR"]
    ids = {node["id"]: "n_" + node["id"].replace(".", "__") for node in graph["nodes"]}
    blockers = {issue["id"]: issue["blockers"] for issue in graph["open"]}
    stack = []
    for node in graph["nodes"]:
        while stack and stack[-1] != node["owner"]:
            lines.append("  " * len(stack) + "end")
            stack.pop()
        indent = "  " * (1 + len(stack))
        name = ids[node["id"]]
        text = _label(node["label"])
        if node["kind"] == "fact":
            marks = [m for m in ("start", "goal") if node[m]]
            if not node["reachable"]:
                marks.append("?")
            label = " · ".join([*marks, text])
            lines.append(f'{indent}{name}(["{label}"])')
        else:
            if node["refinement"] == "open" or node["blocked_by"]:
                text += " · ?"
                missing = blockers.get(node["id"], node["blocked_by"])
                text += " " + ", ".join(missing)
            if node["evidence"]:
                text += " · есть свидетельство"
            if node["expanded"]:
                # Сохраняем контракт рамки даже для неиспользуемого входа.
                need = ", ".join(node["need"]) or "∅"
                give = ", ".join(node["give"])
                text += f" · {need} → {give}"
                lines.append(f'{indent}subgraph {name} ["{text}"]')
                stack.append(node["id"])
            else:
                if node["descendants"]:
                    text += f' · +{node["descendants"]}'
                lines.append(f'{indent}{name}["{text}"]')
    while stack:
        lines.append("  " * len(stack) + "end")
        stack.pop()
    for edge in graph["edges"]:
        lines.append(f'  {ids[edge["source"]]} --> {ids[edge["target"]]}')
    return "\n".join(lines)


def display_states(world):
    lines = ["Явные состояния · " + _line(world["start"])]
    if not world["reachable"]:
        lines.append("Цель недостижима в заданной среде.")
    else:
        lines.append(f'Возможный путь · шагов {world["best"]}')
        for step in world["route"]:
            lines.append(f'  {_line(step["source"])} → {step["action"]} → {_line(step["target"])}')
        if world["guaranteed"]:
            lines.append(f'Гарантия · максимум шагов {world["worst"]}')
            lines.extend(f"  {_line(s)} → {a}" for s, a in world["strategy"].items())
        else:
            lines.append("Гарантии нет.")
    for d in world["deviations"]:
        lines.append(f'  {_line(d["source"])} → {d["action"]} → {_line(d["target"])}'
                     f' · не сохранились или не получены {", ".join(d["missing"])}')
    return "\n".join(lines)


def state_diagram(world):
    lines = ["flowchart LR"]
    ids = {s: f"s{i}" for i, s in enumerate(world["states"])}
    goals = set(world["goals"])
    for state, key in ids.items():
        title = ("start · " if state == world["start"] else "") + ("goal · " if state in goals else "")
        lines.append(f'  {key}(["{title}{_label(state)}"])')
    i = 0
    for state, body in world["states"].items():
        for action, targets in body["post"].items():
            if targets:
                i += 1
                lines.append(f'  {ids[state]} --> a{i}["{action}"]')
                lines.extend(f"  a{i} --> {ids[target]}" for target in targets)
    return "\n".join(lines)
