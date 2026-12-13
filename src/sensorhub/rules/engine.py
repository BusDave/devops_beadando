import operator
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

MAX_CONDITION_LENGTH = 500
MAX_NESTING = 20


class RuleSyntaxError(ValueError):
    def __init__(self, message: str, position: int | None = None) -> None:
        self.position = position
        super().__init__(message if position is None else f"{message} (at position {position})")


# --------------------------------------------------------------------------- tokens

_TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<number>-?\d+(?:\.\d+)?)
  | (?P<string>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
  | (?P<op>==|!=|<=|>=|<|>)
  | (?P<lparen>\()
  | (?P<rparen>\))
  | (?P<ident>[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)
    """,
    re.VERBOSE,
)

_KEYWORDS = {"and", "or", "not", "true", "false", "null"}


@dataclass(frozen=True)
class Token:
    kind: str  # number | string | op | lparen | rparen | ident | keyword | end
    value: str
    pos: int


def _tokenize(source: str) -> list[Token]:
    tokens: list[Token] = []
    pos = 0
    while pos < len(source):
        match = _TOKEN_RE.match(source, pos)
        if match is None:
            raise RuleSyntaxError(f"unexpected character {source[pos]!r}", pos)
        kind = match.lastgroup
        assert kind is not None
        value = match.group()
        if kind == "ident" and value.lower() in _KEYWORDS:
            tokens.append(Token("keyword", value.lower(), pos))
        elif kind != "ws":
            tokens.append(Token(kind, value, pos))
        pos = match.end()
    tokens.append(Token("end", "", pos))
    return tokens


# --------------------------------------------------------------------------- AST


class _Missing:
    def __repr__(self) -> str:
        return "MISSING"


MISSING = _Missing()


@dataclass(frozen=True)
class Literal:
    value: Any


@dataclass(frozen=True)
class Field:
    path: tuple[str, ...]


@dataclass(frozen=True)
class Compare:
    op: str
    left: "Node"
    right: "Node"


@dataclass(frozen=True)
class And:
    left: "Node"
    right: "Node"


@dataclass(frozen=True)
class Or:
    left: "Node"
    right: "Node"


@dataclass(frozen=True)
class Not:
    operand: "Node"


Node = Literal | Field | Compare | And | Or | Not


# --------------------------------------------------------------------------- parser


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.i = 0
        self.depth = 0

    @property
    def current(self) -> Token:
        return self.tokens[self.i]

    def _advance(self) -> Token:
        token = self.tokens[self.i]
        self.i += 1
        return token

    def _is_keyword(self, word: str) -> bool:
        return self.current.kind == "keyword" and self.current.value == word

    def parse(self) -> Node:
        if self.current.kind == "end":
            raise RuleSyntaxError("condition is empty", 0)
        node = self._or()
        if self.current.kind != "end":
            raise RuleSyntaxError(f"unexpected {self.current.value!r}", self.current.pos)
        return node

    def _or(self) -> Node:
        node = self._and()
        while self._is_keyword("or"):
            self._advance()
            node = Or(node, self._and())
        return node

    def _and(self) -> Node:
        node = self._not()
        while self._is_keyword("and"):
            self._advance()
            node = And(node, self._not())
        return node

    def _not(self) -> Node:
        if self._is_keyword("not"):
            self._advance()
            return Not(self._not())
        return self._comparison()

    def _comparison(self) -> Node:
        left = self._operand()
        if self.current.kind == "op":
            op = self._advance().value
            right = self._operand()
            return Compare(op, left, right)
        return left

    def _operand(self) -> Node:
        token = self.current
        if token.kind == "number":
            self._advance()
            return Literal(float(token.value) if "." in token.value else int(token.value))
        if token.kind == "string":
            self._advance()
            return Literal(_unescape(token.value[1:-1]))
        if token.kind == "keyword" and token.value in {"true", "false", "null"}:
            self._advance()
            return Literal({"true": True, "false": False, "null": None}[token.value])
        if token.kind == "ident":
            self._advance()
            return Field(tuple(token.value.split(".")))
        if token.kind == "lparen":
            self._advance()
            self.depth += 1
            if self.depth > MAX_NESTING:
                raise RuleSyntaxError("too many nested parentheses", token.pos)
            node = self._or()
            if self.current.kind != "rparen":
                raise RuleSyntaxError("missing ')'", self.current.pos)
            self._advance()
            self.depth -= 1
            return node
        if token.kind == "end":
            raise RuleSyntaxError("unexpected end of condition", token.pos)
        raise RuleSyntaxError(f"unexpected {token.value!r}", token.pos)


def _unescape(raw: str) -> str:
    return re.sub(r"\\(.)", r"\1", raw)


@lru_cache(maxsize=1024)
def compile_condition(source: str) -> Node:
    """Parse a condition string into an AST (cached). Raises RuleSyntaxError."""
    if len(source) > MAX_CONDITION_LENGTH:
        raise RuleSyntaxError(f"condition longer than {MAX_CONDITION_LENGTH} characters")
    return _Parser(_tokenize(source)).parse()


# --------------------------------------------------------------------------- evaluation

_ORDERING: dict[str, Callable[[Any, Any], bool]] = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _same_type(a: Any, b: Any) -> bool:
    if _is_number(a) and _is_number(b):
        return True
    return type(a) is type(b)


def _lookup(data: Mapping[str, Any], path: tuple[str, ...]) -> Any:
    current: Any = data
    for part in path:
        if not isinstance(current, Mapping) or part not in current:
            return MISSING
        current = current[part]
    return current


def _value(node: Node, data: Mapping[str, Any]) -> Any:
    if isinstance(node, Literal):
        return node.value
    if isinstance(node, Field):
        return _lookup(data, node.path)
    return _eval(node, data)


def _compare(op: str, left: Any, right: Any) -> bool:
    if left is MISSING or right is MISSING:
        return False
    if op == "==":
        return _same_type(left, right) and left == right
    if op == "!=":
        return not (_same_type(left, right) and left == right)
    both_numbers = _is_number(left) and _is_number(right)
    both_strings = isinstance(left, str) and isinstance(right, str)
    if not (both_numbers or both_strings):
        return False
    return _ORDERING[op](left, right)


def _eval(node: Node, data: Mapping[str, Any]) -> bool:
    match node:
        case Compare(op, left, right):
            return _compare(op, _value(left, data), _value(right, data))
        case And(left, right):
            return _eval(left, data) and _eval(right, data)
        case Or(left, right):
            return _eval(left, data) or _eval(right, data)
        case Not(operand):
            return not _eval(operand, data)
        case Field() | Literal():
            value = _value(node, data)
            return value is not MISSING and bool(value)
    raise TypeError(f"unknown node {node!r}")  # pragma: no cover


def evaluate(condition: str | Node, data: Mapping[str, Any]) -> bool:
    node = compile_condition(condition) if isinstance(condition, str) else condition
    return _eval(node, data)


# --------------------------------------------------------------------------- templates

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)\s*\}\}")


def render_template(template: str, context: Mapping[str, Any]) -> str:
    """Replace ``{{ field.path }}`` placeholders; missing fields render as ``n/a``."""

    def _sub(match: re.Match[str]) -> str:
        value = _lookup(context, tuple(match.group(1).split(".")))
        if value is MISSING or value is None:
            return "n/a"
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    return _PLACEHOLDER_RE.sub(_sub, template)
