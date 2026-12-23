"""Достижимость в plan 1. Наружу выходят только результаты целого действия."""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path

from .plan import Plan, validate


@dataclass
class Closure:
    known: set[str]
    missing: list[str]
    route: list[str]
    blockers: list[str]


@dataclass
class Analysis:
    plan: Plan
    revision: str
    targets: dict[tuple[str, str], int]
    blocks: dict[str | None, Closure]

    @property
    def ok(self):
        return all(not result.missing for result in self.blocks.values())


def _close(block, items, results):
    # Ровно входы владельца. Соседние и внешние факты не дают скрытых предпосылок.
    known = set(block.need)
    waiting = defaultdict(list)
    left = {}
    ready = deque()
    for name in block.actions:
        if name in results and results[name].missing:
            continue
        needs = items[name].need.keys() - known
        left[name] = len(needs)
        if not needs:
            ready.append(name)
        for fact in needs:
            waiting[fact].append(name)

    produced = {}
    order = []
    while ready:
        name = ready.popleft()
        order.append(name)
        for fact in items[name].give:
            if fact in known:
                continue
            known.add(fact)
            produced[fact] = name
            for other in waiting[fact]:
                left[other] -= 1
                if not left[other]:
                    ready.append(other)

    # Одно свидетельство выводимости. Отсекаем лишние шаги без поиска минимума.
    missing = [fact for fact in block.give if fact not in known]
    required = {produced[f] for f in block.give if f in produced}
    for name in reversed(order):
        if name in required:
            required.update(produced[f] for f in items[name].need if f in produced)
    route = [name for name in order if name in required] if not missing else []
    # При сворачивании не терять недостающий вход даже за цепочкой зависимостей.
    blockers = list(missing)
    if missing:
        producers = defaultdict(list)
        for name in block.actions:
            for fact in items[name].give:
                producers[fact].append(name)
        seen = set(missing)
        for fact in blockers:
            for name in producers[fact]:
                for need in items[name].need:
                    if need not in known and need not in seen:
                        seen.add(need)
                        blockers.append(need)
    return Closure(known, missing, route, blockers)


def analyze(plan: Plan, root=Path(".")):
    revision, targets = validate(plan, Path(root))
    results = {}
    # Порядок объявления всегда ставит владельца раньше его потомков.
    for item in reversed(plan.items.values()):
        if item.actions:
            results[item.name] = _close(item, plan.items, results)
    results[None] = _close(plan.root, plan.items, results)
    return Analysis(plan, revision, targets, results)
