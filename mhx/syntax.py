"""Source locations, lexical analysis and recursive descent."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Site:
    line: int
    column: int


class Error(Exception):
    def __init__(self, site, message, category="runtime error"):
        super().__init__(message)
        self.site = site
        self.category = category


@dataclass(frozen=True)
class Token:
    site: Site
    kind: str
    value: object


KEYWORDS = set("let set when otherwise while task return compute record mut "
               "true false and or not".split())
WORD = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
DIGITS = re.compile(r"[0-9]+")
ESCAPES = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}


def lex(source):
    depth = 0
    lines = source.split("\n")
    for line_no, line in enumerate(lines, 1):
        pos = 0
        while pos < len(line):
            char = line[pos]
            site = Site(line_no, pos + 1)
            if char in " \t":
                pos += 1
                continue
            if char == "#":
                break
            if char == '"':
                pos += 1
                chars = []
                while pos < len(line) and line[pos] != '"':
                    char = line[pos]
                    if char == "\\":
                        pos += 1
                        if pos == len(line):
                            break
                        if line[pos] not in ESCAPES:
                            raise Error(Site(line_no, pos + 1), "unknown string escape", "lexical error")
                        char = ESCAPES[line[pos]]
                    chars.append(char)
                    pos += 1
                if pos == len(line):
                    raise Error(site, "unterminated string", "lexical error")
                pos += 1
                yield Token(site, "string", "".join(chars))
                continue
            match = WORD.match(line, pos)
            if match:
                value = match[0]
                pos = match.end()
                yield Token(site, value if value in KEYWORDS else "name", value)
                continue
            match = DIGITS.match(line, pos)
            if match:
                pos = match.end()
                yield Token(site, "integer", int(match[0]))
                continue
            pair = line[pos:pos + 2]
            if pair in {"->", "==", "!=", "<=", ">="}:
                pos += 2
                yield Token(site, pair, pair)
                continue
            if char not in "{}()[];:,.=+-*/%<>":
                raise Error(site, f"unexpected character {char!r}", "lexical error")
            if char in "([":
                depth += 1
            elif char in ")]":
                depth = max(0, depth - 1)
            pos += 1
            yield Token(site, char, char)
        if not depth and line_no < len(lines):
            yield Token(Site(line_no, len(line) + 1), "newline", None)
    yield Token(Site(line_no, len(line) + 1), "EOF", None)


@dataclass(frozen=True)
class Node:
    site: Site


@dataclass(frozen=True)
class Literal(Node):
    value: object


@dataclass(frozen=True)
class Name(Node):
    name: str


@dataclass(frozen=True)
class Array(Node):
    items: tuple


@dataclass(frozen=True)
class Index(Node):
    base: Node
    index: Node


@dataclass(frozen=True)
class Field(Node):
    base: Node
    name: str


@dataclass(frozen=True)
class Unary(Node):
    op: str
    value: Node


@dataclass(frozen=True)
class Binary(Node):
    op: str
    left: Node
    right: Node


@dataclass(frozen=True)
class Argument(Node):
    value: Node
    mutable: bool


@dataclass(frozen=True)
class Call(Node):
    name: str
    args: tuple


@dataclass(frozen=True)
class Let(Node):
    name: str
    annotation: Token | None
    value: Node


@dataclass(frozen=True)
class Set(Node):
    target: Node
    value: Node


@dataclass(frozen=True)
class When(Node):
    test: Node
    yes: tuple
    no: tuple


@dataclass(frozen=True)
class While(Node):
    test: Node
    body: tuple


@dataclass(frozen=True)
class Return(Node):
    value: Node | None


@dataclass(frozen=True)
class Expression(Node):
    value: Node


@dataclass(frozen=True)
class Parameter(Node):
    name: str
    annotation: Token | None
    mutable: bool = False


@dataclass(frozen=True)
class Function(Node):
    name: str
    params: tuple
    result: Token | None
    body: tuple
    compute: bool


@dataclass(frozen=True)
class Record(Node):
    name: str
    fields: tuple


class Parser:
    def __init__(self, source):
        self.tokens = list(lex(source))
        self.pos = 0

    @property
    def current(self):
        return self.tokens[self.pos]

    def take(self, *kinds):
        if self.current.kind in kinds:
            token = self.current
            self.pos += 1
            return token
        return None

    def expect(self, kind):
        token = self.take(kind)
        if token is None:
            self.fail(f"expected {kind!r}, found {self.current.kind!r}")
        return token

    def fail(self, message, site=None):
        raise Error(site or self.current.site, message, "syntax error")

    def skip(self, *kinds):
        while self.take(*kinds):
            pass

    def sequence(self, end, item):
        items = []
        self.skip("newline", ";")
        while self.current.kind != end:
            if self.current.kind == "EOF":
                self.expect(end)
            items.append(item())
            if self.current.kind != end and not self.take("newline", ";"):
                self.fail(f"expected statement separator or {end!r}, found {self.current.kind!r}")
            self.skip("newline", ";")
        self.expect(end)
        return tuple(items)

    def program(self):
        return self.sequence("EOF", self.top_item)

    def top_item(self):
        if token := self.take("record"):
            name = self.expect("name").value
            self.expect("{")
            self.skip("newline")
            fields = [self.parameter(field=True)]
            while self.take(","):
                self.skip("newline")
                if self.current.kind == "}":
                    break
                fields.append(self.parameter(field=True))
            self.skip("newline")
            self.expect("}")
            return Record(token.site, name, tuple(fields))
        compute = self.take("compute")
        if compute or self.current.kind == "task":
            token = self.expect("task")
            name = self.expect("name").value
            self.expect("(")
            params = self.comma_list(")", self.parameter)
            result = self.annotation() if self.take("->") else None
            return Function(token.site, name, params, result, self.block(), bool(compute))
        return self.statement()

    def annotation(self):
        token = self.expect("name")
        if self.take("["):
            self.expect("]")
            return Token(token.site, "name", token.value + "[]")
        return token

    def parameter(self, field=False):
        mutable = not field and bool(self.take("mut"))
        name = self.expect("name")
        if field:
            self.expect(":")
            annotation = self.annotation()
        else:
            annotation = self.annotation() if self.take(":") else None
        return Parameter(name.site, name.value, annotation, mutable)

    def comma_list(self, end, parse_item):
        items = []
        if self.current.kind != end:
            items.append(parse_item())
            while self.take(","):
                items.append(parse_item())
        self.expect(end)
        return tuple(items)

    def block(self):
        self.expect("{")
        return self.sequence("}", self.statement)

    def statement(self):
        if token := self.take("let"):
            name = self.expect("name").value
            annotation = self.annotation() if self.take(":") else None
            self.expect("=")
            return Let(token.site, name, annotation, self.expr())
        if token := self.take("set"):
            target = self.postfix()
            if not isinstance(target, (Name, Index, Field)):
                self.fail("invalid assignment target", target.site)
            self.expect("=")
            return Set(token.site, target, self.expr())
        if token := self.take("when"):
            test = self.expr()
            yes = self.block()
            before_newlines = self.pos
            self.skip("newline")
            if self.take("otherwise"):
                return When(token.site, test, yes, self.block())
            self.pos = before_newlines
            return When(token.site, test, yes, ())
        if token := self.take("while"):
            return While(token.site, self.expr(), self.block())
        if token := self.take("return"):
            value = None if self.current.kind in {"newline", ";", "}", "EOF"} else self.expr()
            return Return(token.site, value)
        value = self.expr()
        return Expression(value.site, value)

    def chain(self, operand, *operators):
        result = operand()
        while token := self.take(*operators):
            result = Binary(token.site, token.kind, result, operand())
        return result

    def expr(self):
        return self.chain(self.conjunction, "or")

    def conjunction(self):
        return self.chain(self.negation, "and")

    def negation(self):
        if token := self.take("not"):
            return Unary(token.site, token.kind, self.negation())
        return self.chain(self.ordering, "==", "!=")

    def ordering(self):
        return self.chain(self.sum, "<", "<=", ">", ">=")

    def sum(self):
        return self.chain(self.product, "+", "-")

    def product(self):
        return self.chain(self.unary, "*", "/", "%")

    def unary(self):
        if token := self.take("+", "-"):
            return Unary(token.site, token.kind, self.unary())
        return self.postfix()

    def postfix(self):
        result = self.primary()
        while True:
            if token := self.take("["):
                result = Index(token.site, result, self.expr())
                self.expect("]")
            elif token := self.take("."):
                result = Field(token.site, result, self.expect("name").value)
            else:
                return result

    def argument(self):
        mutable = bool(self.take("mut"))
        value = self.expr()
        return Argument(value.site, value, mutable)

    def primary(self):
        if token := self.take("integer", "string"):
            return Literal(token.site, token.value)
        if token := self.take("true", "false"):
            return Literal(token.site, token.kind == "true")
        if token := self.take("name"):
            if self.take("("):
                return Call(token.site, token.value, self.comma_list(")", self.argument))
            return Name(token.site, token.value)
        if self.take("("):
            result = self.expr()
            self.expect(")")
            return result
        if token := self.take("["):
            return Array(token.site, self.comma_list("]", self.expr))
        self.fail(f"expected expression, found {self.current.kind!r}")
