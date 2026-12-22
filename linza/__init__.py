"""Фронтенд языка Linza."""
from .model import Document, Expr, LinzaError, Node
from .parser import parse, parse_file

__all__ = ["Document", "Expr", "LinzaError", "Node", "parse", "parse_file"]
