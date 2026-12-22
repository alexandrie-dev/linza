"""Проверка размещения без импорта исходников."""
import os
from pathlib import Path

from .model import LinzaError


def check_path(path):
    path = Path(path)
    if path.suffix != ".linza" or path.parent.name != "linza" or path.absolute().parent.parent.name == "linza":
        raise LinzaError(path, 1, "ожидается D/linza/имя.linza без вложенных каталогов linza")
    if path.is_symlink() or path.parent.is_symlink():
        raise LinzaError(path, 1, "модель и её каталог должны быть обычными файлами и каталогами")


def layout(root):
    root = Path(root)
    if not root.is_dir():
        raise LinzaError(root, 1, "ожидается каталог проекта")

    def fail(exc):
        raise LinzaError(exc.filename, 1, exc.strerror)

    files = []
    for folder, dirs, names in os.walk(root, onerror=fail):
        dirs.sort()
        relative = Path(folder).relative_to(root)
        if relative.name == "linza" and "linza" in dirs:
            raise LinzaError(Path(folder) / "linza", 1, "вложение linza/linza запрещено")
        for name in sorted(names):
            if name.endswith(".linza"):
                path = Path(folder) / name
                check_path(path)
                if "linza" in relative.parts[:-1]:
                    raise LinzaError(path, 1, "модель должна лежать непосредственно в D/linza/")
                files.append(path)
    return files
