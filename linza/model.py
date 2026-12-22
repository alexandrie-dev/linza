"""Общее дерево Linza. Номера строк начинаются с единицы."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


class LinzaError(ValueError):
    def __init__(self, path, line, message):
        self.path, self.line, self.message = Path(path), line, message
        super().__init__(f"{path}:{line}: {message}")


@dataclass(frozen=True)
class Expr:
    op: str
    args: tuple[Expr, ...] = ()
    value: str | int | bool | None = None


@dataclass
class Node:
    kind: str
    line: int
    name: str = ""
    text: str = ""
    type: str = ""
    params: list[tuple[str, str]] = field(default_factory=list)
    expr: Expr | None = None
    children: list[Node] = field(default_factory=list)
    otherwise: list[Node] = field(default_factory=list)


@dataclass
class Document:
    path: Path
    name: str
    text: str
    nodes: list[Node]
    line: int
    filename: str = ""

    @property
    def source(self) -> Path:
        return self.path.parent.parent / (self.filename or self.path.stem + ".py")
