"""Проверка поведения по примерам spec.md и дереву Linza."""

from dataclasses import dataclass
import json
import re

from ._interpret import ContractError, execute, probes, violated
from ._observe import ObservationError, observe
from .layout import check_path
from .semantic import check
from .model import Document, LinzaError, Node


@dataclass(frozen=True)
class Report:
    ok: bool
    message: str
    checked: int = 0

    def format(self):
        return f"{self.message} | Успешных вызовов Python: {self.checked}"


def _display(value):
    """Сохранить само число даже при отказе десятичного форматирования."""
    try:
        return str(value)
    except ValueError:
        return hex(value)


@dataclass
class _Case:
    fn: Node
    args: tuple
    origin: str
    expected: object = None

    def label(self):
        args = ", ".join(_display(x) for x in self.args)
        suffix = "," if len(self.args) == 1 else ""
        return f"{self.origin} {self.fn.name}({args}{suffix})"


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("повтор ключа")
    return dict(pairs)


def _examples(doc, functions):
    path = doc.source.with_name("spec.md")
    start = None
    covered = set()
    for line, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if start is None:
            if raw == "```linza-examples":
                start = line
            continue
        if raw == "```":
            start = None
            continue
        if not raw.strip():
            continue
        try:
            row = json.loads(raw, object_pairs_hook=_unique)
        except (ValueError, RecursionError) as exc:
            raise LinzaError(path, line, f"ошибка JSON: {exc}") from exc
        if type(row) is not dict or set(row) != {"fn", "args", "expect"}:
            raise LinzaError(path, line, "требуются ровно fn, args, expect")
        key = row["fn"]
        if not isinstance(key, str) or not re.fullmatch(
                r"[A-Za-z][A-Za-z0-9_]*\.[A-Za-z][A-Za-z0-9_]*", key):
            raise LinzaError(path, line, "ожидается fn вида module.function")
        module, name = key.split(".")
        args, expected = row["args"], row["expect"]
        if type(args) is not list or any(type(x) not in (int, bool) for x in [*args, expected]):
            raise LinzaError(path, line, "args — массив, значения только int или bool")
        if module != doc.name:
            continue
        if name not in functions:
            raise LinzaError(path, line, f"неизвестная функция {key}")
        fn = functions[name]
        if [type(x).__name__ for x in args] != [t for _, t in fn.params]:
            raise LinzaError(path, line, f"аргументы не соответствуют {key}")
        if type(expected).__name__ != fn.type:
            raise LinzaError(path, line, f"тип expect не соответствует {key}")
        covered.add(name)
        yield _Case(fn, tuple(args), f"{path}:{line}", expected)
    if start is not None:
        raise LinzaError(path, start, "не закрыт блок linza-examples")
    missing = functions.keys() - covered
    if missing:
        raise LinzaError(path, 1, "нет примеров для " + ", ".join(sorted(missing)))


def _environment(case):
    return dict(zip((name for name, _ in case.fn.params), case.args))


def _inputs(doc, cases, functions):
    known = {(c.fn.name, c.args) for c in cases}
    yield from cases
    for fn in functions.values():
        for args in probes(fn):
            if (fn.name, args) not in known:
                yield _Case(fn, args, f"{doc.path}:{fn.line} проба")


def _plan(doc, cases, functions):
    for case in _inputs(doc, cases, functions):
        env = _environment(case)
        try:
            line = violated(case.fn, "requires", env)
            if line is not None:
                if case.expected is None:
                    continue
                raise ContractError(f"пример нарушает requires, строка {line}")
            value = execute(case.fn.children, env.copy())
            if type(value).__name__ != case.fn.type:
                raise ContractError("ошибка типа ответа Linza")
            mismatch = case.expected is not None and value != case.expected
            failure = None
            try:
                line = violated(case.fn, "ensures", dict(env, result=value))
                if line is not None:
                    failure = f"нарушено ensures, строка {line}"
            except ContractError as exc:
                failure = str(exc)
            if mismatch or failure:
                prefix = f"spec.md ожидает {_display(case.expected)}, " if mismatch else ""
                suffix = f", {failure}" if failure else ""
                raise ContractError(f"{prefix}Linza вернула {_display(value)}{suffix}")
        except ContractError as exc:
            raise ContractError(f"{case.label()}: {exc}") from exc
        yield case, value


def verify(document: Document, *, allow_exec=False, timeout=None) -> Report:
    """Сначала проверить весь план, затем до первого расхождения наблюдать Python."""
    try:
        check_path(document.path)
        check(document)
        if timeout is not None and (type(timeout) not in (int, float)
                                    or not 0 < timeout < float("inf")):
            raise ValueError("ожидается положительный тайм-аут в секундах")
        # Два прохода по одной спецификации. В памяти только явные примеры
        # и домены, даже если декартово произведение существенно больше.
        functions = {n.name: n for n in document.nodes if n.kind == "fn"}
        if not functions:
            raise ContractError("нет функций для проверки через verify. Для flow используйте trace")
        cases = tuple(_examples(document, functions))
        size = sum(1 for _ in _plan(document, cases, functions))
    except (ValueError, OSError, RecursionError) as exc:
        return Report(False, str(exc))
    if allow_exec is not True:
        return Report(False, f"Linza и spec.md согласованы на {size} входах. "
                      "Python не запускался. Требуется явное согласие --allow-exec")
    if not document.source.is_file() or document.source.is_symlink():
        return Report(False, f"ожидается обычный файл {document.source}")
    for count, (case, expected) in enumerate(_plan(document, cases, functions)):
        try:
            actual = observe(document.source, case.fn.name, list(case.args), allow_exec=allow_exec, timeout=timeout)
            if type(actual) is not type(expected):
                raise ObservationError(f"тип {type(actual).__name__}, получено {_display(actual)}")
            line = violated(case.fn, "ensures", dict(_environment(case), result=actual))
            if line is not None:
                raise ObservationError(f"получено {_display(actual)}, нарушено ensures, строка {line}")
            if actual != expected:
                raise ObservationError(f"получено {_display(actual)}")
        except (ObservationError, ContractError) as exc:
            return Report(False, f"{case.label()}: ожидалось {_display(expected)}, "
                          f"Python ({document.source}): {exc}", count)
    return Report(True, "Совпадение на проверенных входах", size)
