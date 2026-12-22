"""Наблюдение одного вызова доверенного кода в отдельном процессе."""

import json
from pathlib import Path
import subprocess
import sys


class ObservationError(Exception):
    """Не удалось получить ответ допустимого типа."""


# Передаём данные через stdin. В строку программы ничего не подставляется.
_WORKER = """
import contextlib, json, os, sys, types

path, name, args = json.load(sys.stdin)
phase = "загрузка"
try:
    with open(os.devnull, 'w') as sink, contextlib.redirect_stdout(sink):
        # run_path импортирует pkgutil уже с изменённым sys.path.
        # Компилируем только указанный файл до подключения соседей.
        with open(path, 'rb') as source:
            code = compile(source.read(), path, 'exec')
        module = types.ModuleType('<run_path>')
        namespace = vars(module)
        namespace.update(__file__=path, __cached__=None, __package__='')
        sys.path.insert(0, os.path.dirname(path))
        previous = sys.argv[0]
        sys.argv[0] = path
        sys.modules['<run_path>'] = module
        try:
            exec(code, namespace)
        finally:
            sys.modules.pop('<run_path>', None)
            sys.argv[0] = previous
        phase = "поиск функции"
        function = namespace[name]
        phase = "вызов"
        result = function(*args)
    phase = "передача ответа"
    if type(result) not in (int, bool):
        reply = [False, 'тип ответа ' + type(result).__name__]
    else:
        reply = [True, result]
    print(json.dumps(reply))
except BaseException as exc:
    print(json.dumps([False, phase + ': ' + type(exc).__name__ + ': ' + str(exc)]))
"""


def observe(path: Path, name: str, args: list, *, allow_exec: bool, timeout=None):
    if allow_exec is not True:
        raise ObservationError("требуется явное разрешение --allow-exec")
    try:
        process = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "-c", _WORKER],
            input=json.dumps([str(path.absolute()), name, args]).encode("ascii"),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
        if process.returncode:
            raise ObservationError(f"код завершения процесса {process.returncode}")
        ok, value = json.loads(process.stdout)
    except subprocess.TimeoutExpired as exc:
        raise ObservationError(f"нет ответа за {exc.timeout} с") from exc
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        raise ObservationError(f"сбой обмена с процессом: {exc}") from exc
    if ok is False and type(value) is str:
        raise ObservationError(value)
    if ok is not True or type(value) not in (int, bool):
        raise ObservationError("некорректный ответ процесса")
    return value
