"""Явная конечная среда для проверки обещаний верхнего уровня плана."""
from collections import defaultdict, deque

from .model import LinzaError


def _layers(goals, post, universal):
    # Обратный обход по слоям. Для возможности достаточно одного преемника,
    # для гарантии ждём последний исход одного и того же действия.
    incoming = defaultdict(list)
    left = {}
    for pair, outcomes in post.items():
        left[pair] = len(outcomes)
        for target in outcomes:
            incoming[target].append(pair)
    distance = dict.fromkeys(goals, 0)
    queue = deque(goals)
    choice = {}
    while queue:
        target = queue.popleft()
        for pair in incoming[target]:
            source, action = pair
            left[pair] -= 1
            if source in distance or (universal and left[pair]):
                continue
            distance[source] = distance[target] + 1
            choice[source] = (action, target)
            queue.append(source)
    return distance, choice


def evaluate(analysis, data, path="<states>"):
    def fail(message):
        raise LinzaError(path, 1, message)

    def names(values, label):
        if not isinstance(values, list) or not all(isinstance(s, str) for s in values):
            fail(f"{label} — ожидается список имён")
        if len(set(values)) != len(values):
            fail(f"{label} — повтор имени")
        return values

    if not isinstance(data, dict) or set(data) != {"start", "states"} or not isinstance(data["states"], dict):
        fail("ожидаются start и объект states")
    states, start = data["states"], data["start"]
    if not isinstance(start, str) or start not in states:
        fail("неизвестное начальное состояние")
    plan = analysis.plan
    facts, post, goals = {}, {}, []
    top = set(plan.root.facts)
    for state, body in states.items():
        if not isinstance(state, str) or not state.strip() or not isinstance(body, dict) or set(body) != {"facts", "post"}:
            fail(f"для состояния {state!r} укажите facts и post")
        facts[state] = set(names(body["facts"], state))
        if not facts[state] <= top:
            fail(f"{state} — допустимы только факты верхнего уровня")
        if plan.root.give.keys() <= facts[state]:
            goals.append(state)
        if not isinstance(body["post"], dict):
            fail(f"{state} — post должен быть объектом")
        for action, targets in body["post"].items():
            step = plan.items.get(action)
            if not step or step.kind != "action" or step.owner is not None:
                fail(f"{state} — неизвестное действие верхнего уровня {action}")
            if not names(targets, f"{state}.{action}"):
                continue
            if action in analysis.blocks and analysis.blocks[action].missing:
                fail(f"{state} — не обосновано раскрытие {action}")
            if not step.need.keys() <= facts[state]:
                fail(f"{state} — не выполнены need для {action}")
            post[state, action] = targets
    if facts[start] != plan.root.need.keys():
        fail("факты начального состояния расходятся со start плана")

    deviations = []
    for (state, action), targets in post.items():
        expected = facts[state] | plan.items[action].give.keys()
        for target in targets:
            if target not in states:
                fail(f"{state}.{action} — неизвестный исход {target}")
            if not facts[target] <= expected:
                fail(f"{state}.{action} — переход в {target} добавляет факты вне give")
            if expected != facts[target]:
                deviations.append(dict(source=state, action=action, target=target,
                                       missing=sorted(expected - facts[target])))

    distance, witness = _layers(goals, post, False)
    bound, policy = _layers(goals, post, True)
    route = []
    current = start
    while current in witness:
        action, target = witness[current]
        route.append(dict(source=current, action=action, target=target))
        current = target
    return dict(start=start, goals=goals, reachable=start in distance, guaranteed=start in bound,
                best=distance.get(start), worst=bound.get(start), route=route, deviations=deviations,
                strategy={s: pair[0] for s, pair in policy.items()}, states=states)
