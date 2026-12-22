"""Наблюдаемые шаги сценария. Текстовое условие не вычисляется."""
from collections import defaultdict, deque

from .model import LinzaError


def read_flow(parser, indent, header=True):
    """Тот же лексический слой, что у fn. Условия и результаты в кавычках."""
    nodes = []
    phase = 0
    while parser.rows and parser.rows[-1][1] >= indent:
        parser.take(indent)
        kind = parser.kind
        if kind in ("uses", "requires", "ensures"):
            rank = ("uses", "requires", "ensures").index(kind) + 1
            if not header or phase > rank or (kind == "uses" and phase):
                raise parser.error("порядок в flow — uses?, requires*, ensures*, тело")
            phase = rank
            node = parser.binding() if kind == "uses" else parser.quoted()
        else:
            phase = 4
            if kind == "step":
                node = parser.named()
                if parser.rows and parser.rows[-1][1] > indent:
                    node.children = read_flow(parser, indent + 2, False)
            elif kind in ("if", "each"):
                node = parser.quoted()
                node.children = read_flow(parser, indent + 2, False)
                if kind == "if":
                    if not parser.rows or parser.rows[-1][1:] != (indent, "else"):
                        raise LinzaError(parser.path, node.line, "после if ожидается else")
                    parser.take(indent)
                    node.otherwise = read_flow(parser, indent + 2, False)
            elif kind == "return":
                node = parser.quoted()
            else:
                raise parser.error("в теле flow ожидается step, if, each или return")
        nodes.append(node)
    if phase != 4:
        raise parser.error("ожидается непустое тело сценария")
    return nodes


def check_flow(flow, ports, bind, fail):
    names = {}

    def visit(nodes):
        done = False
        for node in nodes:
            if done:
                fail(node, "недостижимая строка после возврата")
            if node.kind == "step":
                bind(node, node.name, names)
                done = visit(node.children)
            elif node.kind == "if":
                left = visit(node.children)
                right = visit(node.otherwise)
                done = left and right
            elif node.kind == "each":
                visit(node.children)  # коллекция может быть пуста
            elif node.kind == "return":
                done = True
            elif node.kind == "uses" and node.name not in ports:
                fail(node, f"неизвестный порт {node.name}")
        return done

    if not visit(flow.children):
        fail(flow, f"не все пути {flow.name} завершаются return")


def _compile(flow, outcomes=None):
    """Начальное замыкание, видимые переходы и шаг из замкнутого множества."""
    # Номера строк служат состояниями. 0 — выход. Переход без события
    # открывает все возможные ветви до следующего наблюдаемого шага.
    empty = defaultdict(set)
    action = {}

    def compile_block(nodes, after):
        for node in reversed(nodes):
            line = node.line
            if node.kind == "return":
                if outcomes is not None:
                    outcomes[line] = node.text
                empty[line].add(0)
                after = line
            elif node.kind == "each":
                empty[line].update((after, compile_block(node.children, line)))
                after = line
            elif node.kind == "if":
                empty[line].update((compile_block(node.children, after),
                                    compile_block(node.otherwise, after)))
                after = line
            elif node.kind == "step":
                if node.children:
                    after = compile_block(node.children, after)
                else:
                    action[line] = (node.name, after)
                    after = line
        return after

    def closure(states):
        pending = list(states)
        while pending:
            for dest in empty[pending.pop()]:
                if dest not in states:
                    pending.append(dest)
                    states.add(dest)
        return frozenset(states)

    def advance(states, event):
        return closure({action[s][1] for s in states
                        if s in action and _matches(action[s][0], event)})

    start = closure({compile_block(flow.children, 0)})
    return start, action, advance


def _matches(expected, actual):
    # Сравниваем содержимое строк без вызова чужого __eq__.
    return str.__eq__(expected, actual) is True


def _find_flow(doc, name):
    from .semantic import check

    check(doc)
    flow = next((n for n in doc.nodes if n.kind == "flow" and _matches(n.name, name)), None)
    if flow is None:
        raise LinzaError(doc.path, doc.line, f"не найден flow {name}")
    return flow


def distinguish(left, right, name, *, compare_returns=True):
    """Сравнить одноимённые flow по множествам исходов или только по порядку.

    Вернуть лексикографически первое среди кратчайших различающих слов.
    () различает модели уже на пустом журнале. None означает равенство
    наблюдений на всех конечных журналах. Условия не вычисляются.
    """
    labels_l, labels_r = {}, {}
    start_l, actions_l, advance_l = _compile(_find_flow(left, name), labels_l)
    start_r, actions_r, advance_r = _compile(_find_flow(right, name), labels_r)

    def enabled(states, actions):
        return {actions[s][0] for s in states if s in actions}

    def observe(states, labels):
        if compare_returns:
            return {labels[s] for s in states if s in labels}
        return 0 in states

    start = (start_l, start_r)
    pending = deque([start])
    parent = {start: None}
    while pending:
        pair = pending.popleft()
        l_states, r_states = pair
        if observe(l_states, labels_l) != observe(r_states, labels_r):
            word = []
            while parent[pair] is not None:
                pair, event = parent[pair]
                word.append(event)
            return tuple(reversed(word))
        # Остальные буквы ведут обе стороны в общий безвыходный тупик.
        events = enabled(l_states, actions_l) | enabled(r_states, actions_r)
        for event in sorted(events):
            child = (advance_l(l_states, event), advance_r(r_states, event))
            if child not in parent:
                parent[child] = (pair, event)
                pending.append(child)
    return None


def check_trace(doc, name, events):
    """Сверить полный журнал вызова с допустимыми путями. Успех или LinzaError."""
    flow = _find_flow(doc, name)
    states, action, advance = _compile(flow)
    count = 0
    for event in events:
        count += 1
        next_states = advance(states, event)
        if not next_states:
            break
        states = next_states
    else:
        if 0 in states:
            return
        count += 1
        event = "конец журнала"
    lines = sorted(states & action.keys())
    expected = [action[s][0] for s in lines]
    if 0 in states:
        expected.append("конец журнала")
    raise LinzaError(doc.path, lines[0] if lines else flow.line,
                     f"событие {count}, получено {event!r}, ожидалось {' или '.join(expected)}")
