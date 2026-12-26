"""Flatten one entry module and the package modules it imports into a single script.

Standard library imports stay as imports. Any other import must come from a package that is
flattened (the project's own, or the kit) or be allowed by the caller.
"""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from .errors import BuildError
from .project import Package
from .sourcemap import Origin

STDLIB = sys.stdlib_module_names
SHEBANG = "#!/usr/bin/env python3\n"
# PEP 723 distribution name (normalized) -> import name, where they differ.
IMPORT_NAMES = {"pyyaml": "yaml"}
PEP723_RE = re.compile(r"(?m)^# /// (?P<type>[a-zA-Z0-9-]+)$\s(?P<content>(^#(| .*)$\s)+)^# ///$")


@dataclass(frozen=True)
class ScriptMetadata:
    block: str
    dependencies: tuple[str, ...]

    @property
    def import_names(self) -> frozenset[str]:
        return frozenset(_import_name(dep) for dep in self.dependencies)


@dataclass(frozen=True)
class Entry:
    """The module a hook starts from."""

    path: Path
    # Set when the builder wrote the module; ``path`` then names no real file.
    text: str | None = None
    # Third-party packages it may import; None takes them from its PEP 723 block.
    allowed: frozenset[str] | None = None
    # Code put before / after the standard library imports.
    before_imports: str = ""
    after_imports: str = ""


@dataclass(frozen=True)
class Packages:
    """The packages that get flattened. The project's own comes first."""

    members: tuple[Package, ...]
    # Path from the source root that stands for lines the builder wrote.
    builder: str

    @property
    def own(self) -> Package:
        return self.members[0]

    def named(self, module: str) -> Package | None:
        top = module.split(".")[0]
        return next((p for p in self.members if p.name == top), None)

    def _locate(self, path: Path) -> tuple[Package, str] | None:
        for package in self.members:
            if path.is_relative_to(package.root.resolve()):
                return package, path.relative_to(package.root.resolve()).as_posix()
        return None

    def label(self, path: Path) -> str:
        """Short name of a module. It never depends on where a package is installed."""
        located = self._locate(path)
        assert located is not None
        package, relative = located
        return relative if package is self.own else f"{package.name}/{relative}"

    def origin(self, path: Path, kind: str, line: int) -> Origin:
        located = self._locate(path)
        assert located is not None
        package, relative = located
        if package.source is None:
            return Origin("kit", self.builder)
        return Origin(kind, f"{package.source}/{relative}", line)

    def check_inlinable(self, path: Path) -> Path:
        path = path.resolve()
        located = self._locate(path)
        if located is None:
            raise BuildError(f"import resolves outside {self.own.name}/: {path}")
        package, relative = located
        if any(relative == item or relative.startswith(f"{item}/") for item in package.excluded):
            raise BuildError(f"cannot inline {self.label(path)}: it is not meant to be in a hook")
        return path


@dataclass
class _Module:
    path: Path
    source: str
    tree: ast.Module
    # Package modules it imports names from.
    targets: set[Path] = field(default_factory=set)
    # ``from .a import f as g`` -> {"g": "f"}: flattened to ``g = f``.
    aliases: dict[str, str] = field(default_factory=dict)


def _is_docstring(node: ast.stmt) -> bool:
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


# --- PEP 723 ---


def _import_name(dependency: str) -> str:
    match = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", dependency.strip())
    if not match:
        raise BuildError(f"invalid PEP 723 dependency: {dependency!r}")
    name = re.sub(r"[-_.]+", "-", match.group(0)).lower()
    return IMPORT_NAMES.get(name, name.replace("-", "_"))


def read_script_metadata(source: str) -> ScriptMetadata | None:
    """Return the module's PEP 723 ``script`` block, if any."""
    blocks = [m for m in PEP723_RE.finditer(source) if m.group("type") == "script"]
    if not blocks:
        return None
    if len(blocks) > 1:
        raise BuildError("multiple PEP 723 script blocks")
    content = "".join(
        line[2:] if line.startswith("# ") else line[1:]
        for line in blocks[0].group("content").splitlines(keepends=True)
    )
    try:
        data = tomllib.loads(content)
    except tomllib.TOMLDecodeError as exc:
        raise BuildError(f"invalid PEP 723 script block: {exc}") from exc
    dependencies = data.get("dependencies", [])
    if not isinstance(dependencies, list) or not all(isinstance(d, str) for d in dependencies):
        raise BuildError("PEP 723 dependencies must be a list of strings")
    for dependency in dependencies:
        _import_name(dependency)
    return ScriptMetadata(block=blocks[0].group(0), dependencies=tuple(dependencies))


def _block_lines(source: str, block: str) -> tuple[int, int]:
    first = source.count("\n", 0, source.index(block)) + 1
    return first, first + block.count("\n")


# --- names a module binds ---


def _module_scope(body: list[ast.stmt]) -> Iterator[ast.stmt]:
    """Statements that run in the module's own scope, those in ``if`` / ``try`` included."""
    for node in body:
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        for name in ("body", "orelse", "finalbody"):
            yield from _module_scope(getattr(node, name, []))
        for part in (*getattr(node, "handlers", []), *getattr(node, "cases", [])):
            yield from _module_scope(part.body)


def _assigned(node: ast.stmt) -> list[ast.expr]:
    if isinstance(node, ast.Assign):
        return node.targets
    if isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.For, ast.AsyncFor)):
        return [node.target]
    if isinstance(node, (ast.With, ast.AsyncWith)):
        return [item.optional_vars for item in node.items if item.optional_vars is not None]
    return []


def _defined_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in _module_scope(tree.body):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        for target in _assigned(node):
            names.update(
                n.id
                for n in ast.walk(target)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
            )
    return {name for name in names if not (name.startswith("__") and name.endswith("__"))}


def _import_bindings(tree: ast.Module, packages: Packages) -> dict[str, str]:
    """Names bound by imports that stay in the output -> what they refer to."""
    bindings: dict[str, str] = {}
    for node in _module_scope(tree.body):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                bindings[alias.asname or top] = alias.name if alias.asname else top
        elif isinstance(node, ast.ImportFrom) and not _is_future(node):
            if not _is_package_import(node, packages):
                for alias in node.names:
                    bindings[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return bindings


# --- imports ---


def _is_future(node: ast.stmt) -> bool:
    return isinstance(node, ast.ImportFrom) and node.module == "__future__" and node.level == 0


def _is_package_import(node: ast.ImportFrom, packages: Packages) -> bool:
    return bool(node.level) or packages.named(node.module or "") is not None


def _import_tops(node: ast.stmt) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name.split(".")[0] for alias in node.names]
    if isinstance(node, ast.ImportFrom) and not node.level:
        return [(node.module or "").split(".")[0]]
    return []


def _module_file(base: Path) -> Path | None:
    for candidate in (base / "__init__.py", base.parent / f"{base.name}.py"):
        if candidate.is_file():
            return candidate
    return None


def _import_base(node: ast.ImportFrom, current: Path, packages: Packages) -> Path:
    """The folder or module (without ``.py``) that ``from ... import`` names."""
    parts = node.module.split(".") if node.module else []
    if node.level:
        base = current.parent
        for _ in range(node.level - 1):
            base = base.parent
    else:
        package = packages.named(node.module or "")
        assert package is not None
        base = package.root
        parts = parts[1:]
    return base.joinpath(*parts)


def _add_package_import(
    node: ast.ImportFrom, module: _Module, packages: Packages, bound: dict[Path, set[str]]
) -> Path:
    """Check one ``from <package module> import ...``; return the module it reads."""
    where = f"{module.path}:{node.lineno}"
    base = _import_base(node, module.path, packages)
    found = _module_file(base)
    target = None if found is None else packages.check_inlinable(found)
    names: set[str] = set()
    if target is not None:
        if target not in bound:
            tree = ast.parse(target.read_text(encoding="utf-8"))
            relatives = {
                alias.asname or alias.name
                for item in tree.body
                if isinstance(item, ast.ImportFrom) and _is_package_import(item, packages)
                for alias in item.names
            }
            bound[target] = _defined_names(tree) | set(_import_bindings(tree, packages)) | relatives
        names = bound[target]
    for alias in node.names:
        if alias.name == "*":
            raise BuildError(f"{where}: import the names one by one instead of '*'")
        if alias.name in names:
            continue
        if _module_file(base / alias.name) is not None:
            raise BuildError(
                f"{where}: {alias.name} is a module, and a module does not exist in a flattened "
                f"hook; import the names you use: from "
                f"{'.' * node.level}{node.module + '.' if node.module else ''}{alias.name} "
                "import <name>"
            )
        if target is not None:
            raise BuildError(f"{where}: {packages.label(target)} does not define {alias.name}")
    if target is None:
        raise BuildError(f"{where}: cannot resolve module file: {base}")
    for alias in node.names:
        if alias.asname and alias.asname != alias.name:
            module.aliases[alias.asname] = alias.name
    return target


def _defining_modules(node: ast.ImportFrom, target: Path, packages: Packages) -> set[Path]:
    """Where the imported names are defined, seen through the kit's ``__init__.py`` files.

    One type of another agent would otherwise bring in all of that agent's conversions. The
    author's own package is read as written: importing a submodule there may have an effect.
    """
    if target.name != "__init__.py" or packages.own.root.resolve() in target.parents:
        return {target}
    sources = {
        alias.name: item
        for item in ast.parse(target.read_text(encoding="utf-8")).body
        if isinstance(item, ast.ImportFrom) and _is_package_import(item, packages)
        for alias in item.names
    }
    if not all(alias.name in sources for alias in node.names):
        return {target}
    found: set[Path] = set()
    for alias in node.names:
        item = sources[alias.name]
        module = _module_file(_import_base(item, target, packages))
        assert module is not None
        found.add(packages.check_inlinable(module))
    return found


def _check_imports(module: _Module, packages: Packages, allowed: frozenset[str]) -> None:
    """Only top-level imports are flattened; one inside a function would fail at run time."""
    top_level = {id(node) for node in module.tree.body}
    for node in ast.walk(module.tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        where = f"{module.path}:{node.lineno}"
        nested = id(node) not in top_level
        if isinstance(node, ast.ImportFrom) and _is_package_import(node, packages):
            if nested:
                raise BuildError(
                    f"{where}: a package import inside a function/block cannot be inlined; "
                    "move it to module top level"
                )
            continue
        for top in _import_tops(node):
            if packages.named(top) is not None:
                raise BuildError(
                    f"{where}: import {top} binds a module, and a module does not exist in a "
                    f"flattened hook; use: from {top}... import <name>"
                )
            if top not in STDLIB and top not in allowed:
                raise BuildError(
                    f"{where}: import {top} is outside {packages.own.name}/ and not declared "
                    "in hook.yaml or a PEP 723 block"
                )


def _collect(entry: Entry, packages: Packages, allowed: frozenset[str]) -> list[_Module]:
    """The entry and every module it needs, dependencies first."""
    entry_path = entry.path.resolve()
    modules: dict[Path, _Module] = {}
    bound: dict[Path, set[str]] = {}

    def visit(path: Path) -> None:
        if path in modules:
            return
        text = entry.text if path == entry_path and entry.text is not None else None
        if text is None:
            text = path.read_text(encoding="utf-8")
        if path != entry_path and read_script_metadata(text) is not None:
            raise BuildError(
                f"{path}: only the entry module may declare a PEP 723 block; "
                "a hook with a module lists its dependencies in hook.yaml"
            )
        try:
            module = modules[path] = _Module(path, text, ast.parse(text))
        except SyntaxError as exc:
            raise BuildError(f"{path}:{exc.lineno}: {exc.msg}") from exc
        _check_imports(module, packages, allowed)
        for node in module.tree.body:
            if isinstance(node, ast.ImportFrom) and _is_package_import(node, packages):
                target = _add_package_import(node, module, packages, bound)
                for source in _defining_modules(node, target, packages):
                    module.targets.add(source)
                    visit(source)

    visit(entry_path)
    visiting: set[Path] = set()
    order: dict[Path, _Module] = {}

    def add(path: Path) -> None:
        if path in order:
            return
        if path in visiting:
            raise BuildError(f"circular import involving {path}")
        visiting.add(path)
        for target in sorted(modules[path].targets, key=packages.label):
            add(target)
        visiting.remove(path)
        order[path] = modules[path]

    add(entry_path)
    return list(order.values())


def _merge_imports(
    modules: list[_Module], packages: Packages
) -> tuple[list[str], list[str], list[str]]:
    """Deduplicated ``(__future__, stdlib, third-party)`` import lines."""
    sections: tuple[list[str], list[str], list[str]] = ([], [], [])
    for module in modules:
        for node in module.tree.body:
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            if isinstance(node, ast.ImportFrom) and _is_package_import(node, packages):
                continue
            if _is_future(node):
                section = sections[0]
            else:
                section = sections[1 if all(t in STDLIB for t in _import_tops(node)) else 2]
            text = ast.unparse(node)
            if text not in section:
                section.append(text)
    return sections


def _check_name_collisions(modules: list[_Module], packages: Packages) -> None:
    """Fail when two modules bind the same top-level name to different things.

    Flattened, the later one would silently replace the earlier one. Imports count too:
    ``import datetime`` and ``from datetime import datetime`` shadow each other.
    """
    owner: dict[str, tuple[_Module, str]] = {}
    for module in modules:
        label = packages.label(module.path)
        bound = {name: f"def:{label}" for name in _defined_names(module.tree)}
        for name, target in module.aliases.items():
            bound.setdefault(name, f"alias:{target}")
        for name, target in _import_bindings(module.tree, packages).items():
            bound.setdefault(name, f"import:{target}")
        for name in sorted(bound):
            first, first_kind = owner.setdefault(name, (module, bound[name]))
            if first is module or first_kind == bound[name]:
                continue
            both = first_kind.startswith("def:") and bound[name].startswith("def:")
            raise BuildError(
                f"top-level name {name!r} is {'defined' if both else 'bound'} differently in "
                f"{packages.label(first.path)} and {label}; rename one (or import it the same "
                "way) before inlining"
            )


# --- output ---


def _is_main_guard(node: ast.stmt) -> bool:
    if not isinstance(node, ast.If) or not isinstance(node.test, ast.Compare):
        return False
    test = node.test
    operands = [test.left, *test.comparators]
    return (
        len(test.ops) == 1
        and isinstance(test.ops[0], ast.Eq)
        and any(isinstance(o, ast.Name) and o.id == "__name__" for o in operands)
        and any(isinstance(o, ast.Constant) and o.value == "__main__" for o in operands)
    )


def _remaining_lines(
    module: _Module, *, skip_main_guard: bool = False, skip_lines: tuple[int, int] | None = None
) -> list[tuple[int, str]]:
    """``(source line number, line)`` kept after dropping the docstring and imports.

    Leading and trailing empty lines are dropped and the last line always ends with a newline.
    """
    body = module.tree.body
    ranges = [
        (node.lineno, node.end_lineno or node.lineno)
        for index, node in enumerate(body)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        or (index == 0 and _is_docstring(node))
        or (skip_main_guard and _is_main_guard(node))
    ]
    if skip_lines:
        ranges.append(skip_lines)
    kept = [
        (i, line)
        for i, line in enumerate(module.source.splitlines(True), 1)
        if not (i == 1 and line.startswith("#!")) and not any(a <= i <= b for a, b in ranges)
    ]
    while kept and kept[0][1] == "\n":
        kept.pop(0)
    while kept and kept[-1][1] == "\n":
        kept.pop()
    if kept and not kept[-1][1].endswith("\n"):
        kept[-1] = (kept[-1][0], kept[-1][1] + "\n")
    return kept


def render(entry: Entry, packages: Packages) -> tuple[str, list[Origin]]:
    """The flattened script (unformatted) and the :class:`Origin` of every line."""
    text = entry.text if entry.text is not None else entry.path.read_text(encoding="utf-8")
    metadata = read_script_metadata(text)
    allowed = entry.allowed
    if allowed is None:
        allowed = metadata.import_names if metadata else frozenset()
    *inlined, main = _collect(entry, packages, allowed)
    _check_name_collisions([*inlined, main], packages)
    future, stdlib, third_party = _merge_imports([*inlined, main], packages)

    built = Origin("build", packages.builder)
    imports = Origin("imports", packages.builder)
    lines: list[tuple[str, Origin]] = []

    def emit(text: str, origin: Origin = built) -> None:
        # Every chunk ends with a newline, so chunk lines are output lines.
        lines.extend((line, origin) for line in text.splitlines(True))

    def emit_source(module: _Module, kept: list[tuple[int, str]], kind: str) -> None:
        for number, line in kept:
            written = module is main and entry.text is not None
            lines.append((line, built if written else packages.origin(module.path, kind, number)))

    def emit_module(module: _Module, name: str, kind: str, kept: list[tuple[int, str]]) -> None:
        emit(f"\n# --- {name} ---\n")
        emit("".join(f"{alias} = {target}\n" for alias, target in module.aliases.items()))
        emit_source(module, kept, kind)

    emit(SHEBANG)
    block = _block_lines(main.source, metadata.block) if metadata else None
    if metadata and block:
        block_text = (metadata.block + "\n").splitlines(True)
        emit_source(main, list(enumerate(block_text, block[0])), "metadata")
    if main.tree.body and _is_docstring(main.tree.body[0]):
        node = main.tree.body[0]
        docstring = (ast.get_source_segment(main.source, node) or "") + "\n"
        emit_source(main, list(enumerate(docstring.splitlines(True), node.lineno)), "docstring")
    else:
        emit('"""Generated hook script."""\n')
    emit(f"\n# AUTO-GENERATED by {packages.builder}. Do not edit.\n\n")
    if future:
        emit("\n".join(future) + "\n", imports)
        emit("\n")
    emit(entry.before_imports)
    if stdlib:
        emit("\n".join(stdlib) + "\n", imports)
    emit(entry.after_imports)
    if third_party:
        emit("\n")
        emit("\n".join(third_party) + "\n", imports)

    for module in inlined:
        kept = _remaining_lines(module, skip_main_guard=True)
        emit_module(module, f"inlined from {packages.label(module.path)}", "inlined", kept)
    name = "entry" if entry.text is not None else packages.label(main.path)
    emit_module(main, name, "adapter", _remaining_lines(main, skip_lines=block))
    return "".join(line for line, _ in lines), [origin for _, origin in lines]


def check_contract(text: str, packages: Packages) -> None:
    """What every generated script promises: its head, and no import of a flattened package."""
    if not text.startswith(SHEBANG):
        raise BuildError("complete file must start with python3 shebang")
    rest = text.split("\n", 1)[1].lstrip("\n")
    if rest.startswith("# /// script\n"):
        end = rest.find("\n# ///\n")
        if end < 0:
            raise BuildError("unterminated PEP 723 block after shebang")
        rest = rest[end + len("\n# ///\n") :].lstrip("\n")
    if not rest.startswith(('"""', "'''")):
        raise BuildError(
            "shebang (then an optional PEP 723 block) must be followed by the entry docstring"
        )
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.ImportFrom) and node.level:
            raise BuildError("relative import left in complete file")
        for top in _import_tops(node) if isinstance(node, ast.stmt) else []:
            if packages.named(top) is not None:
                raise BuildError(f"{top} import left in complete file")
