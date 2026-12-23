"""Снимок входов сверки. Не запускает проект и не утверждает эквивалентность."""
from difflib import unified_diff
from hashlib import sha256
import json

from .layout import layout
from .model import LinzaError
from .parser import parse
from .semantic import check


def _read(path):
    if path.is_symlink() or not path.is_file():
        raise LinzaError(path, 1, "ожидается обычный файл без символьной ссылки")
    return path.read_bytes()


def snapshot(root):
    models = layout(root)
    if not models:
        raise LinzaError(root, 1, "нет моделей для сверки")
    hashes = {}
    for model in models:
        data = _read(model)
        try:
            doc = parse(data.decode("utf-8"), model)
        except UnicodeDecodeError:
            raise LinzaError(model, 1, "ожидается UTF-8") from None
        check(doc)
        hashes[model] = sha256(data).hexdigest()
        spec = doc.source.with_name("spec.md")
        paths = [doc.source]
        if any(node.kind == "fn" for node in doc.nodes) or spec.exists() or spec.is_symlink():
            paths.append(spec)
        for path in paths:
            if path not in hashes:
                hashes[path] = sha256(_read(path)).hexdigest()
    files = {path.relative_to(root).as_posix(): digest for path, digest in hashes.items()}
    return json.dumps(files, indent=2, sort_keys=True) + "\n"


def compare(root, current):
    path = root / "linza.lock"
    try:
        previous = _read(path).decode("utf-8")
    except UnicodeDecodeError:
        raise LinzaError(path, 1, "ожидается UTF-8") from None
    if previous != current:
        diff = unified_diff(previous.splitlines(True), current.splitlines(True),
                            fromfile=str(path), tofile="текущие файлы")
        raise LinzaError(path, 1, "требуется повторная сверка\n" + "".join(diff))
