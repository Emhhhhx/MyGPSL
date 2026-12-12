"""Source locations, the lexer, and the recursive-descent parser."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Site:
    line: int
    column: int


class Error(Exception):
    def __init__(self, site, code, message, *, static=False):
        super().__init__(message)
        self.site = site
        self.code = code
        self.static = static


@dataclass(frozen=True)
class Token:
    site: Site
    kind: str
    value: object


KEYWORDS = set("do end when elif else let var for in while break continue record enum task "
               "return compute mut true false none and or not".split())
WORD = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
DIGITS = re.compile(r"[0-9]+")
ESCAPES = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}
CLOSERS = {"(": ")", "[": "]", "{": "}"}
COMPARISONS = ("==", "!=", "<", "<=", ">", ">=")


def syntax_error(site, message):
    raise Error(site, "E_SYNTAX", message, static=True)


def lex(source):
    delimiters = []
    separated = False
    lines = source.split("\n")
    for line_no, line in enumerate(lines, 1):
        pos = 0
        while pos < len(line):
            char = line[pos]
            site = Site(line_no, pos + 1)
            if char in " \t\r":
                pos += 1
                continue
            if char == "#":
                break
            if char == ";":
                pos += 1
                if not separated:
                    yield Token(site, "SEP", None)
                separated = True
                continue
            separated = False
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
                            syntax_error(Site(line_no, pos + 1), "unknown string escape")
                        char = ESCAPES[line[pos]]
                    chars.append(char)
                    pos += 1
                if pos == len(line):
                    syntax_error(site, "unterminated string")
                pos += 1
                yield Token(site, "string", "".join(chars))
                continue
            if match := WORD.match(line, pos):
                value = match[0]
                pos = match.end()
                yield Token(site, value if value in KEYWORDS else "name", value)
                continue
            if match := DIGITS.match(line, pos):
                pos = match.end()
                yield Token(site, "integer", int(match[0]))
                continue
            pair = line[pos:pos + 2]
            if pair in {"->", "==", "!=", "<=", ">=", "+=", "-=", "//", "??"}:
                pos += 2
                yield Token(site, pair, pair)
                continue
            if char not in "{}()[]:,.=+-*%<>?":
                syntax_error(site, f"unexpected character {char!r}")
            if char in CLOSERS:
                delimiters.append(CLOSERS[char])
            elif char in CLOSERS.values():
                if not delimiters or delimiters.pop() != char:
                    syntax_error(site, f"unexpected closing delimiter {char!r}")
            pos += 1
            yield Token(site, char, char)
        if not delimiters and not separated and line_no < len(lines):
            yield Token(Site(line_no, len(line) + 1), "SEP", None)
            separated = True
    site = Site(line_no, len(line) + 1)
    if delimiters:
        syntax_error(site, f"expected {delimiters[-1]!r}, found end of file")
    yield Token(site, "EOF", None)


@dataclass(frozen=True, eq=False)
class Node:
    site: Site


@dataclass(frozen=True, eq=False)
class Literal(Node):
    value: object


@dataclass(frozen=True, eq=False)
class Name(Node):
    name: str


@dataclass(frozen=True, eq=False)
class Array(Node):
    items: tuple


@dataclass(frozen=True, eq=False)
class Index(Node):
    base: Node
    index: Node


@dataclass(frozen=True, eq=False)
class Field(Node):
    base: Node
    name: str


@dataclass(frozen=True, eq=False)
class Unary(Node):
    op: str
    value: Node


@dataclass(frozen=True, eq=False)
class Binary(Node):
    op: str
    left: Node
    right: Node


@dataclass(frozen=True, eq=False)
class Argument(Node):
    value: Node
    mutable: bool
    name: str | None = None


@dataclass(frozen=True, eq=False)
class Call(Node):
    callee: Node
    args: tuple


@dataclass(frozen=True, eq=False)
class Declaration(Node):
    name: str
    annotation: Token | None
    value: Node
    mutable: bool


@dataclass(frozen=True, eq=False)
class Assign(Node):
    target: Node
    op: str
    value: Node


@dataclass(frozen=True, eq=False)
class When(Node):
    branches: tuple
    otherwise: tuple | None


@dataclass(frozen=True, eq=False)
class While(Node):
    test: Node
    body: tuple


@dataclass(frozen=True, eq=False)
class For(Node):
    name: str
    sequence: Node
    body: tuple


@dataclass(frozen=True, eq=False)
class Break(Node):
    pass


@dataclass(frozen=True, eq=False)
class Continue(Node):
    pass


@dataclass(frozen=True, eq=False)
class Return(Node):
    value: Node | None


@dataclass(frozen=True, eq=False)
class Expression(Node):
    value: Node


@dataclass(frozen=True, eq=False)
class Parameter(Node):
    name: str
    annotation: Token | None
    mutable: bool
    default: Node | None = None


@dataclass(frozen=True, eq=False)
class Function(Node):
    name: str
    params: tuple
    result: Token | None
    body: tuple
    compute: bool


@dataclass(frozen=True, eq=False)
class Record(Node):
    name: str
    fields: tuple


@dataclass(frozen=True, eq=False)
class Enum(Node):
    name: str
    members: tuple


def root_name(node):
    while isinstance(node, (Index, Field)):
        node = node.base
    return node if isinstance(node, Name) else None


class Parser:
    def __init__(self, source):
        self.tokens = list(lex(source))
        self.pos = 0

    @property
    def current(self):
        return self.tokens[self.pos]

    def take(self, *kinds):
        token = self.current
        if token.kind in kinds:
            self.pos += 1
            return token
        return None

    def expect(self, kind):
        token = self.take(kind)
        if token is None:
            self.fail(f"expected {kind!r}, found {self.current.kind!r}")
        return token

    def fail(self, message):
        syntax_error(self.current.site, message)

    def sequence(self, item, *ends):
        self.take("SEP")
        items = []
        while self.current.kind not in ends:
            if self.current.kind == "EOF":
                self.fail(f"expected block terminator {ends[0]!r}, found end of file")
            items.append(item())
            if self.current.kind not in ends and not self.take("SEP"):
                self.fail("expected statement separator or block terminator")
        return tuple(items)

    def program(self):
        return self.sequence(self.top_item, "EOF")

    def top_item(self):
        if token := self.take("enum"):
            name = self.expect("name").value
            self.expect("{")
            members = [self.expect("name")]
            while self.current.kind != "}":
                if self.take(","):
                    if self.current.kind == "}":
                        break
                elif not self.take("SEP") and self.current.site.line == members[-1].site.line:
                    self.fail("expected comma, semicolon or newline between enum members")
                members.append(self.expect("name"))
            self.expect("}")
            return Enum(token.site, name, tuple(members))
        if token := self.take("record"):
            name = self.expect("name").value
            self.expect("{")
            fields = []
            while not self.take("}"):
                fields.append(self.parameter(field=True))
                if self.take(",") and self.current.kind == "}":
                    self.fail("expected field after comma")
            return Record(token.site, name, tuple(fields))
        compute = self.take("compute")
        if compute or self.current.kind == "task":
            token = self.expect("task")
            name = self.expect("name").value
            self.expect("(")
            params = self.comma_list(")", self.parameter)
            result = self.annotation() if self.take("->") else None
            self.expect("do")
            return Function(token.site, name, params, result, self.block(), bool(compute))
        return self.statement()

    def annotation(self):
        token = self.take("name", "none")
        if token is None:
            self.fail("expected a type name")
        if self.take("["):
            self.expect("]")
            token = Token(token.site, "type", token.value + "[]")
        if marker := self.take("?"):
            if token.value == "none":
                syntax_error(marker.site, "none cannot be nullable")
            return Token(token.site, "type", token.value + "?")
        return token

    def parameter(self, field=False):
        mutable = not field and bool(self.take("mut"))
        name = self.expect("name")
        annotation = self.annotation() if (self.expect(":") if field else self.take(":")) else None
        default = self.expr() if field and self.take("=") else None
        return Parameter(name.site, name.value, annotation, mutable, default)

    def comma_list(self, end, parse_item):
        items = []
        if self.current.kind != end:
            items.append(parse_item())
            while self.take(","):
                items.append(parse_item())
        self.expect(end)
        return tuple(items)

    def block(self):
        body = self.sequence(self.statement, "end")
        self.expect("end")
        return body

    def branch(self):
        test = self.expr()
        self.expect("do")
        return test, self.sequence(self.statement, "end", "elif", "else")

    def statement(self):
        if token := self.take("let", "var"):
            name = self.expect("name").value
            annotation = self.annotation() if self.take(":") else None
            self.expect("=")
            return Declaration(token.site, name, annotation, self.expr(), token.kind == "var")
        if token := self.take("when"):
            branches = [self.branch()]
            while self.take("elif"):
                branches.append(self.branch())
            otherwise = (self.sequence(self.statement, "end") if self.take("else") else None)
            self.expect("end")
            return When(token.site, tuple(branches), otherwise)
        if token := self.take("while"):
            test = self.expr()
            self.expect("do")
            return While(token.site, test, self.block())
        if token := self.take("for"):
            name = self.expect("name").value
            self.expect("in")
            iterable = self.expr()
            self.expect("do")
            return For(token.site, name, iterable, self.block())
        if token := self.take("return"):
            stops = {"SEP", "elif", "else", "end", "EOF"}
            return Return(token.site, None if self.current.kind in stops else self.expr())
        if token := self.take("break"):
            return Break(token.site)
        if token := self.take("continue"):
            return Continue(token.site)
        start = self.pos
        value = self.expr()
        if token := self.take("=", "+=", "-="):
            if self.tokens[start].kind != "name" or root_name(value) is None:
                syntax_error(value.site, "invalid assignment target")
            return Assign(token.site, value, token.kind, self.expr())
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
        return self.comparison()

    def comparison(self):
        left = self.coalesce()
        if token := self.take(*COMPARISONS):
            left = Binary(token.site, token.kind, left, self.coalesce())
            if self.current.kind in COMPARISONS:
                self.fail("chained comparisons are not supported")
        return left

    def coalesce(self):
        left = self.sum()
        if token := self.take("??"):
            return Binary(token.site, token.kind, left, self.coalesce())
        return left

    def sum(self):
        return self.chain(self.product, "+", "-")

    def product(self):
        return self.chain(self.unary, "*", "//", "%")

    def unary(self):
        if token := self.take("-"):
            return Unary(token.site, "-", self.unary())
        return self.postfix()

    def postfix(self):
        result = self.primary()
        while True:
            if token := self.take("["):
                result = Index(token.site, result, self.expr())
                self.expect("]")
            elif token := self.take("."):
                result = Field(token.site, result, self.expect("name").value)
            elif self.take("("):
                result = Call(result.site, result, self.comma_list(")", self.argument))
            else:
                return result

    def argument(self):
        if self.current.kind == "name" and self.tokens[self.pos + 1].kind == ":":
            name = self.expect("name")
            self.expect(":")
            return Argument(name.site, self.expr(), False, name.value)
        marker = self.take("mut")
        value = self.expr()
        return Argument(marker.site if marker else value.site, value, bool(marker))

    def primary(self):
        if token := self.take("integer", "string"):
            return Literal(token.site, token.value)
        if token := self.take("true", "false", "none"):
            return Literal(token.site, {"true": True, "false": False, "none": None}[token.kind])
        if token := self.take("name"):
            return Name(token.site, token.value)
        if self.take("("):
            result = self.expr()
            self.expect(")")
            return result
        if token := self.take("["):
            return Array(token.site, self.comma_list("]", self.expr))
        self.fail(f"expected expression, found {self.current.kind!r}")
