"""Select stable, read-only excerpts from one explicitly approved Python source."""
from __future__ import annotations

import ast
import re
from typing import Dict, List, Optional, Set, Tuple


_HEADER = b"# Partial Python reference. Omitted regions still exist. Never copy these markers into the file."
_GAP = b"# ... omitted ..."
_DEFS = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
_PARSE_ERRORS = (SyntaxError, UnicodeError, ValueError, OverflowError, RecursionError)


def _parse(name: str, raw: bytes) -> Tuple[Optional[ast.Module], List[bytes]]:
    if not name.endswith(".py") or not raw or len(raw) > 256 * 1024:
        return None, []
    lines = raw.splitlines(keepends=True)
    if len(lines) > 4096:
        return None, []
    tree = ast.parse(raw.decode("utf-8-sig"))
    if sum(1 for _ in ast.walk(tree)) > 20000:
        return None, []
    return tree, lines


def _names(node: ast.stmt) -> Set[str]:
    if isinstance(node, _DEFS):
        return {node.name}
    if isinstance(node, ast.Assign):
        return {item.id for target in node.targets for item in ast.walk(target)
                if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)}
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return {node.target.id}
    return set()


def _selection(tree: ast.Module, query: str) -> Set[ast.stmt]:
    # A qualified name like Choice.convert should not pull in every convert
    # method in the file. Standalone method names select their enclosing class.
    words = set(re.findall(r"\w+", query))
    bare = set(re.findall(r"(?<![.\w])\w+", query))
    # A traceback often repeats a qualified target as "in convert".
    # Prefer the named class over unrelated classes sharing that method.
    named_methods = {child.name for node in tree.body
                     if isinstance(node, ast.ClassDef) and node.name in words
                     for child in node.body if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))}
    bare.difference_update(named_methods)
    owners: Dict[str, Set[ast.stmt]] = {}
    initial: Set[ast.stmt] = set()
    imports: Set[ast.stmt] = set()
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            imports.add(node)
        elif isinstance(node, (ast.If, ast.Try)) and any(
                isinstance(part, (ast.Import, ast.ImportFrom)) for part in ast.walk(node)):
            imports.add(node)
        names = _names(node)
        for name in names:
            owners.setdefault(name, set()).add(node)
        if names & words:
            initial.add(node)
        if isinstance(node, ast.ClassDef) and any(
                isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name in bare
                for child in node.body):
            initial.add(node)
    if not initial:
        return set()
    # Include local dependencies transitively, including bases, annotations
    # and decorators. Never import the project or follow an external path.
    selected = set(imports)
    pending = set(initial)
    while pending:
        node = pending.pop()
        if node in selected:
            continue
        selected.add(node)
        for item in ast.walk(node):
            if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load):
                pending.update(owners.get(item.id, set()) - selected)
    return selected


def _render(lines: List[bytes], selected: Set[ast.stmt]) -> bytes:
    newline = b"\r\n" if lines[0].endswith(b"\r\n") else b"\n"
    result = [_HEADER + newline]
    cursor = 0
    for node in sorted(selected, key=lambda entry: entry.lineno):
        start = node.lineno - 1
        if isinstance(node, _DEFS) and node.decorator_list:
            start = node.decorator_list[0].lineno - 1
            # Parenthesized multiline decorators may start above the AST expression.
            while start and not lines[start].startswith(b"@"):
                start -= 1
        if node.end_lineno is None:
            raise ValueError("Missing source span")
        if start > cursor:
            gap = lines[cursor:start]
            result.extend([_GAP + newline] if any(line.strip() for line in gap) else gap)
        result.extend(lines[max(start, cursor):node.end_lineno])
        cursor = max(cursor, node.end_lineno)
    if cursor < len(lines):
        result.append(_GAP + newline)
    return b"".join(result)


def matches(name: str, raw: bytes, query: str) -> bool:
    """Decide whether an already approved candidate is mentioned in the task."""
    if not query or not name:
        return False
    # Require the entire canonical workspace path, including its directory.
    # Punctuation can delimit prose, but a slash, prefix or extension cannot.
    left = r"""(?<![^\s`'"(<\[{“‘（【，、：=,])"""
    right = r"""(?=$|[\s`'")>\]}”’）】，。、：,;!?]|[.:](?=\s|$)|:\d)"""
    if re.search(left + re.escape(name) + right, query):
        return True
    # Avoid interpreting words in other paths as symbols in this candidate.
    # Ambiguous verbs and nouns in prose need a code cue (e.g. `get`, get()).
    symbols = " ".join(part for part in query.split()
                       if "/" not in part and "\\" not in part and not re.search(r"\.pyi?\b", part))
    symbols = re.sub(r"(?<![\w.`])(?:get|set|name|add|update|remove|read|write|run|value)\b(?!\s*\()",
                     " ", symbols)
    try:
        tree, _ = _parse(name, raw)
        return tree is not None and bool(_selection(tree, symbols))
    except _PARSE_ERRORS:
        return False


def select(name: str, raw: bytes, query: str, *, required: Optional[Set[str]] = None) -> bytes:
    """Fall back to the authorized full text on uncertainty or under 20% savings."""
    if not query and not required:
        return raw
    try:
        tree, lines = _parse(name, raw)
        if tree is None:
            return raw
        if required:
            # Re-exports and module objects need a full view. Never narrow a
            # mandatory full-text fallback just because another file uses it.
            defined = {symbol for node in tree.body for symbol in _names(node)}
            if not required <= defined:
                return raw
            query += " " + " ".join(sorted(required))
        selected = _selection(tree, query)
        if not selected:
            return raw
        excerpt = _render(lines, selected)
        if len(excerpt) * 5 > len(raw) * 4:
            return raw
        ast.parse(excerpt.decode("utf-8"))
        return excerpt
    except _PARSE_ERRORS:
        return raw
