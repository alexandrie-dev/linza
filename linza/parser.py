"""Построчный разбор Linza 1 без исполнения выражений."""
from pathlib import Path
import json
import re

from .flow import read_flow
from .model import Document, Expr, LinzaError, Node

NAME = r"[A-Za-z][A-Za-z_0-9]*"
TYPE = r"(int|bool)"
TOKEN = re.compile(rf"{NAME}|[0-9]+|//|==|!=|<=|>=|[-+*%<>()]|[^ ]")
COMPARE = {"==", "!=", "<", ">", "<=", ">="}
LEVELS = [{"or"}, {"and"}, {"not"}, COMPARE, {"+", "-"}, {"*", "//", "%"}, {"-"}]


class _Expression:
    def __init__(self, source, error):
        self.tokens = iter(TOKEN.findall(source))
        self.error = error
        self.advance()

    def advance(self):
        self.current = next(self.tokens, "")

    def read(self, level=0):
        token = self.current
        if level == len(LEVELS):
            self.advance()
            if token == "(":
                value = self.read()
                if self.current != ")":
                    raise self.error("ожидается закрывающая скобка )")
                self.advance()
                return value
            if token in ("True", "False"):
                return Expr("bool", value=token == "True")
            if re.fullmatch("0|[1-9][0-9]*", token):
                try:
                    return Expr("int", value=int(token))
                except ValueError:
                    raise self.error("слишком длинное целое") from None
            if re.fullmatch(NAME, token) and token not in ("and", "or", "not"):
                return Expr("name", value=token)
            raise self.error(f"ожидается операнд, получено {token!r}")

        operators = LEVELS[level]
        if level in (2, 6):
            if token in operators:
                self.advance()
                return Expr(token, (self.read(level),))
            return self.read(level + 1)

        left = self.read(level + 1)
        while self.current in operators:
            op = self.current
            self.advance()
            left = Expr(op, (left, self.read(level + 1)))
            if operators == COMPARE and self.current in COMPARE:
                raise self.error("разделите сравнения с помощью and")
        return left


class _Reader:
    def __init__(self, text, path):
        self.path = Path(path)
        self.rows = []
        text = text.replace("\r\n", "\n")
        for number, raw in enumerate(text.split("\n"), 1):
            if "\r" in raw:
                raise LinzaError(path, number, "ожидается перевод строки LF или CRLF")
            if "\t" in raw:
                raise LinzaError(path, number, "замените табуляцию пробелами")
            raw = raw.rstrip(" ")
            body = raw.lstrip(" ")
            if body and not body.startswith("#"):
                self.rows.append((number, len(raw) - len(body), body))
        self.rows.reverse()
        self.eof = text.count("\n") + 1

    def error(self, message):
        return LinzaError(self.path, self.line, message)

    def take(self, indent):
        if not self.rows:
            raise LinzaError(self.path, self.eof, "неожиданный конец файла")
        self.line, actual, self.body = self.rows.pop()
        if actual != indent:
            raise self.error(f"ожидается отступ {indent} проб., получено {actual}")
        self.kind, _, self.rest = self.body.partition(" ")
        self.rest = self.rest.lstrip(" ")

    def match(self, pattern, expected):
        m = re.fullmatch(pattern, self.rest)
        if not m:
            raise self.error(f"ожидается {self.kind} {expected}")
        return m.groups()

    def description(self, raw):
        try:
            if not raw.startswith('"'):
                raise ValueError
            value = json.loads(raw)
            value.encode()
            if not value.strip():
                raise ValueError
            return value
        except UnicodeEncodeError:
            raise self.error("описание содержит одиночный суррогат Unicode") from None
        except ValueError:
            raise self.error("ожидается непустое описание в двойных кавычках JSON") from None

    def named(self):
        name, raw = self.match(rf"({NAME}) +(.+)", 'имя "описание"')
        return Node(self.kind, self.line, name, self.description(raw))


class _Parser(_Reader):
    def expression(self, source):
        parser = _Expression(source, self.error)
        expr = parser.read()
        if parser.current:
            raise self.error(f"лишний элемент выражения {parser.current!r}")
        return expr

    def quoted(self):
        return Node(self.kind, self.line, text=self.description(self.rest))

    def binding(self):
        name, = self.match(rf"({NAME}\.{NAME})", "Фреймворк.порт")
        return Node("uses", self.line, name)

    def block(self, parent, indent):
        nodes = []
        phase = 0
        while self.rows and self.rows[-1][1] >= indent:
            self.take(indent)
            k = self.kind
            node = Node(k, self.line)
            if parent == "entity":
                if k != "field":
                    raise self.error("в entity ожидается field")
                node.name, node.type, raw = self.match(
                    rf"({NAME}) *: *({NAME}) +(.+)", 'имя: тип "описание"')
                node.text = self.description(raw)
            elif parent == "framework":
                if k != "port":
                    raise self.error("в framework ожидается port")
                node = self.named()
            elif k in ("uses", "requires", "ensures"):
                rank = {"uses": 1, "requires": 2, "ensures": 3}[k]
                if parent != "fn" or phase > rank or (phase and k == "uses"):
                    raise self.error("порядок в fn — uses?, requires*, ensures*, тело")
                phase = rank
                if k == "uses":
                    node = self.binding()
                else:
                    node.expr = self.expression(self.rest)
            else:
                phase = 4
                if k == "let":
                    node.name, source = self.match(rf"({NAME}) *= *(.+)", "имя = выражение")
                    node.expr = self.expression(source)
                elif k == "return":
                    node.expr = self.expression(self.rest)
                elif k == "step":
                    node = self.named()
                    node.children = self.block(k, indent + 2)
                elif k == "if":
                    node.expr = self.expression(self.rest)
                    node.children = self.block(k, indent + 2)
                    if not self.rows or self.rows[-1][1:] != (indent, "else"):
                        raise LinzaError(self.path, node.line, "для if требуется else на том же уровне")
                    self.take(indent)
                    node.otherwise = self.block("else", indent + 2)
                else:
                    raise self.error("ожидается let, return, step или if")
            nodes.append(node)
        if not nodes or (parent == "fn" and phase < 4):
            raise self.error(f"требуется тело {parent} с отступом {indent} проб.")
        return nodes

    def document(self):
        self.take(0)
        if self.body != "linza 1":
            raise self.error("ожидается linza 1")
        self.take(0)
        if self.kind != "module":
            raise self.error('ожидается module имя "описание"')
        module = self.named()
        doc = Document(self.path, module.name, module.text, [], module.line)
        if self.rows and self.rows[-1][2].startswith("source "):
            self.take(0)
            doc.filename = self.description(self.rest)
            if (doc.filename in (".", "..") or "/" in doc.filename or "\\" in doc.filename
                    or any(ord(char) < 32 for char in doc.filename)):
                raise self.error("source ожидает имя исходника без пути")
        while self.rows:
            self.take(0)
            if self.kind == "flow":
                node = self.named()
                node.children = read_flow(self, 2)
                doc.nodes.append(node)
                continue
            if self.kind == "fn":
                name, params, typ, raw = self.match(
                    rf"({NAME}) *\(([^()]*)\) *-> *{TYPE} +(.+)", 'имя(параметры) -> тип "описание"')
                node = Node("fn", self.line, name, self.description(raw), typ)
                for char in params:
                    if char != " " and char.isspace():
                        raise self.error(f"в параметрах замените U+{ord(char):04X} обычным пробелом")
                if params.strip(" "):
                    for param in params.split(","):
                        m = re.fullmatch(rf" *({NAME}) *: *{TYPE} *", param)
                        if not m:
                            raise self.error("ожидается параметр вида имя: int или имя: bool")
                        node.params.append(m.groups())
            elif self.kind in ("entity", "framework"):
                node = self.named()
            else:
                raise self.error("ожидается entity, framework, flow или fn")
            node.children = self.block(node.kind, 2)
            doc.nodes.append(node)
        if not doc.nodes:
            raise self.error("после module требуется объявление")
        return doc


def parse(text, path=Path("<input>")):
    parser = _Parser(text, path)
    try:
        return parser.document()
    except RecursionError:
        raise parser.error("слишком глубокая вложенность") from None


def read_text(path):
    path = Path(path)
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise LinzaError(path, exc.object[:exc.start].count(b"\n") + 1, "ожидается UTF-8") from None
    except OSError as exc:
        raise LinzaError(path, 1, f"невозможно прочитать файл ({exc.strerror})") from None


def parse_file(path):
    return parse(read_text(path), path)
