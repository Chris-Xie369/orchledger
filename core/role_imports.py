"""Static import traversal over approved, in-memory Python references only."""
from __future__ import annotations

import ast
from collections import defaultdict, deque
from typing import Dict, Iterator, List, Set, Tuple

from core import ledger, role_focus


def _module(path: str) -> str:
    return path[:-3].removesuffix("/__init__")


def _imports(name: str, view: bytes, wanted: Set[str]) -> Iterator[Tuple[str, str, str]]:
    """Yield local module paths, imported names and the selected module attributes."""
    try:
        tree, _ = role_focus._parse(name, view)
    except role_focus._PARSE_ERRORS:
        return
    if not tree:
        return
    used = set(wanted)
    attributes: Dict[str, Set[str]] = defaultdict(set)
    # A module may be passed as a value as well as accessed by attribute.
    # In that case a list of known attribute names would be incomplete.
    bases = {node.value for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    whole: Set[str] = set()
    imports: List[ast.ImportFrom | ast.Import] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used.add(node.id)
            if node not in bases:
                whole.add(node.id)
        elif isinstance(node, ast.Attribute):
            parts: List[str] = []
            expr: ast.expr = node
            while isinstance(expr, ast.Attribute) and len(parts) <= 32:
                parts.append(expr.attr)
                expr = expr.value
            if isinstance(expr, ast.Name):
                path = ".".join([expr.id, *reversed(parts[1:])])
                attributes[path].add(parts[0])
                if node not in bases and isinstance(node.ctx, ast.Load):
                    whole.add(path + "." + parts[0])
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            imports.append(node)

    def symbols(local: str) -> Set[str]:
        return {"*"} if local in whole else attributes[local] or {"*"}

    for entry in imports:
        if isinstance(entry, ast.Import):
            for alias in entry.names:
                local = alias.asname or alias.name
                owner, _, leaf = local.rpartition(".")
                referenced = leaf in attributes[owner] if owner else local in used
                if referenced:
                    for symbol in symbols(local):
                        yield alias.name.replace(".", "/"), "", symbol
            continue
        module = (entry.module or "").replace(".", "/")
        if entry.level:
            parent = name.split("/")[:-entry.level]
            if not parent or parent == ["src"]:
                continue
            # Keep the exact package root for relative imports.
            module = "/" + "/".join(parent + ([module] if module else []))
        for alias in entry.names:
            local = alias.asname or alias.name
            if local in used or local == "*":
                for symbol in symbols(local):
                    yield module, alias.name, symbol


def resolve(sources: Dict[str, bytes], roots: List[str], query: str) -> Tuple[Dict[str, bytes], dict]:
    """Grow selected views to a fixed point without importing or opening any file.

    The root set consists of mandatory sources and explicit path/symbol hits.
    An edge may add a new file or widen an existing view, including in cycles.
    """
    modules: Dict[str, Set[str]] = defaultdict(set)
    for path in sources:
        if path.endswith(".py"):
            key = _module(path)
            modules["/" + key].add(path)
            modules[key].add(path)
            if key.startswith("src/"):
                modules[key[4:]].add(path)
    views = {name: role_focus.select(name, sources[name], query) for name in roots}
    direct = set(roots)
    queue = deque(roots)
    queued = set(roots)
    requested: Dict[str, Set[str]] = defaultdict(set)
    edges: Set[Tuple[str, str]] = set()
    ambiguous: Set[str] = set()
    expansions = 0
    while queue:
        source = queue.popleft()
        queued.remove(source)
        additions: Dict[str, Set[str]] = defaultdict(set)
        for module, imported, attr in _imports(source, views[source], requested[source]):
            # "from p import m" may be a submodule, not a definition in p.
            child = module + "/" + imported
            nested = bool(imported and child in modules)
            key = child if nested else module
            paths = modules.get(key, set())
            if len(paths) > 1:
                ambiguous.add(key)
                continue
            if not paths:
                continue
            target = next(iter(paths))
            if target == source:
                continue
            edges.add((source, target))
            additions[target].add(attr if nested or not imported else imported)
        for target, symbols in additions.items():
            if symbols <= requested[target]:
                continue
            # A bounded failure is preferable to silently dropping an approved
            # dependency. Direct path matches still work with a smaller pool.
            expansions += 1
            if expansions > 256:
                raise ledger.LedgerError("Too many import expansions. Narrow the candidate file list.")
            requested[target].update(symbols)
            raw = sources[target]
            if views.get(target) != raw:
                views[target] = role_focus.select(target, raw, query if target in direct else "",
                                                   required=requested[target])
            if target not in queued:
                queued.add(target)
                queue.append(target)
    deps = sorted(views.keys() - direct)
    # Dependencies usually survive many edits to the calling file. Put them
    # ahead of changing files in an opening message, independent of discovery.
    ordered = {path: views[path] for path in deps + roots}
    return ordered, dict(dependency_paths=deps, import_edges=[list(edge) for edge in sorted(edges)],
                         ambiguous_imports=len(ambiguous))
