"""A minimal reader and writer for KiCad's S-expression files.

Lists are Python lists, bare atoms are Sym (a str subclass), quoted strings are plain str,
so writing back keeps quoting. Numbers stay atoms; use num() to read them.
"""
from __future__ import annotations

import re
from typing import Iterator, List, Union


class Sym(str):
    """A bare (unquoted) atom: a keyword or a number."""
    __slots__ = ()

    def __repr__(self) -> str:
        return f"Sym({str(self)!r})"


Node = Union[List["Node"], Sym, str]

_TOKEN = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))', re.S)
_UNESCAPE = re.compile(r"\\(.)", re.S)
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r"}


def loads(text: str) -> list:
    """Parse one top-level expression."""
    stack: list[list] = []
    result = None
    position, end = 0, len(text)
    while position < end:
        match = _TOKEN.match(text, position)
        if not match:
            if text[position:].strip():
                raise ValueError(f"unexpected text at {position}: {text[position:position + 20]!r}")
            break
        position = match.end()
        open_, close, quoted, atom = match.groups()
        if open_:
            stack.append([])
        elif close:
            if not stack:
                raise ValueError(f"unbalanced ')' at {position}")
            done = stack.pop()
            if stack:
                stack[-1].append(done)
            else:
                result = done
                break
        elif quoted is not None:
            value = _UNESCAPE.sub(lambda m: _ESCAPES.get(m[1], m[1]), quoted)
            if not stack:
                raise ValueError("string outside a list")
            stack[-1].append(value)
        else:
            if not stack:
                raise ValueError("atom outside a list")
            stack[-1].append(Sym(atom))
    if stack or result is None:
        raise ValueError("unbalanced '(' or empty input")
    return result


def _atom(value) -> str:
    if isinstance(value, Sym):
        return str(value)
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return fmt(value)
    text = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{text}"'


def fmt(value: float) -> str:
    """A number the way KiCad writes it: up to 6 decimals, no trailing zeros."""
    if isinstance(value, int):
        return str(value)
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def dumps(node: Node, indent: int = 0) -> str:
    """Write an expression. Short lists go on one line, the rest one child per line."""
    if not isinstance(node, list):
        return _atom(node)
    pad = "\t" * indent
    if not any(isinstance(child, list) for child in node):
        return pad + "(" + " ".join(_atom(child) for child in node) + ")"
    head = []
    rest = list(node)
    while rest and not isinstance(rest[0], list):
        head.append(_atom(rest.pop(0)))
    lines = [pad + "(" + " ".join(head)]
    for child in rest:
        if isinstance(child, list):
            lines.append(dumps(child, indent + 1))
        else:
            lines.append("\t" * (indent + 1) + _atom(child))
    lines.append(pad + ")")
    return "\n".join(lines)


# --- navigating -------------------------------------------------------------------------

def tag(node: Node) -> str | None:
    return str(node[0]) if isinstance(node, list) and node and isinstance(node[0], Sym) else None


def children(node: list, name: str) -> Iterator[list]:
    for child in node:
        if isinstance(child, list) and child and child[0] == name:
            yield child


def child(node: list, name: str) -> list | None:
    return next(children(node, name), None)


def value(node: list, name: str, default=None):
    """The first value of child (name ...), e.g. value(fp, 'layer') -> 'F.Cu'."""
    found = child(node, name)
    return found[1] if found is not None and len(found) > 1 else default


def num(atom, default: float = 0.0) -> float:
    try:
        return float(atom)
    except (TypeError, ValueError):
        return default


def xy(node: list | None, default=(0.0, 0.0)) -> tuple[float, float]:
    """(start 1 2) / (at 1 2 90) -> (1.0, 2.0)."""
    if node is None or len(node) < 3:
        return default
    return num(node[1]), num(node[2])


def points(node: list) -> list[tuple[float, float]]:
    """(pts (xy ..) (xy ..)) or a parent holding pts -> coordinates (arcs in pts are skipped)."""
    pts = node if tag(node) == "pts" else child(node, "pts")
    return [xy(p) for p in children(pts, "xy")] if pts is not None else []
