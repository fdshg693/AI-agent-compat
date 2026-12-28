"""Flattening: what is merged, what is refused, and that the result really runs."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from agent_hook_kit.build import BuildError, build
from agent_hook_kit.build.builder import project_packages
from agent_hook_kit.build.inliner import (
    SHEBANG,
    Entry,
    Packages,
    check_contract,
    import_name,
    render,
)
from helpers import kit_project, write

HEAD = '"""demo"""\n\n'
FOLDER = "kit_hooks/hooks/demo"


def packages(root: Path) -> Packages:
    return project_packages(kit_project(root, ""))


def flatten(root: Path, entry: str, **modules: str) -> str:
    """One script from ``entry`` and the helper modules next to it."""
    known = packages(root)
    for name, text in modules.items():
        write(root / FOLDER / f"{name}.py", text)
    return render(Entry(root / FOLDER / "__entry__.py", HEAD + entry), known)[0]


def output(tmp_path: Path, entry: str, **modules: str) -> str:
    """Flatten ``entry``, run it, and return what it prints."""
    script = tmp_path / "flattened.py"
    write(script, flatten(tmp_path, entry, **modules))
    result = subprocess.run([sys.executable, "-I", str(script)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def fails(tmp_path: Path, message: str, entry: str, **modules: str) -> None:
    with pytest.raises(BuildError, match=message):
        flatten(tmp_path, entry, **modules)


def test_modules_are_flattened_in_dependency_order(tmp_path: Path) -> None:
    printed = output(
        tmp_path,
        "from kit_hooks.hooks.demo.b import twice\n\nprint(twice(4))\n",
        a='"""a"""\n\nVALUE = 7\n',
        b="from .a import VALUE\n\n\ndef twice(n):\n    return n * 2 + VALUE\n",
    )
    assert printed == "15"


def test_renamed_imports_become_assignments(tmp_path: Path) -> None:
    printed = output(
        tmp_path,
        "from .a import f as g\nfrom .b import h\n\nprint(g(), h())\n",
        a="def f():\n    return 1\n",
        b="from .a import f as g\n\n\ndef h():\n    return g() + 1\n",
    )
    assert printed == "1 2"


def test_renamed_reexport(tmp_path: Path) -> None:
    printed = output(
        tmp_path,
        "from .b import g as shown\n\nprint(shown())\n",
        a="def f():\n    return 1\n",
        b="from .a import f as g\n",
    )
    assert printed == "1"


def test_names_bound_inside_blocks_can_be_imported(tmp_path: Path) -> None:
    text = "try:\n    import json\nexcept ImportError:\n    json = None\nif json:\n    X = 3\n"
    assert output(tmp_path, "from .a import X\n\nprint(X)\n", a=text) == "3"


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("from . import a", "a is a module"),
        ("from kit_hooks.hooks.demo import a", "a is a module"),
        ("import kit_hooks.hooks.demo.a", "import kit_hooks binds a module"),
        ("import kit_hooks.hooks.demo.a as a", "import kit_hooks binds a module"),
        ("import agent_hook_kit", "import agent_hook_kit binds a module"),
        ("from .a import *", r"instead of '\*'"),
        ("from .a import MISSING", "a.py does not define MISSING"),
        ("from .nothing import X", "cannot resolve module file"),
        ("import requests", "import requests is outside kit_hooks/"),
        ("from requests import get", "import requests is outside kit_hooks/"),
        ("def f():\n    import requests", "import requests is outside kit_hooks/"),
        ("def f():\n    from .a import X", "move it to module top level"),
        ("from agent_hook_kit.testing import HookTester", "not meant to be in a hook"),
        ("from agent_hook_kit.build import build", "not meant to be in a hook"),
        ("from .....outside import X", "cannot resolve module file|outside kit_hooks/"),
    ],
)
def test_imports_that_would_break_at_run_time(tmp_path: Path, line: str, message: str) -> None:
    fails(tmp_path, message, f"{line}\n", a="X = 1\n")


@pytest.mark.parametrize(
    ("entry", "other", "message"),
    [
        ("from .a import f\n\nLIMIT = 2\n", "LIMIT = 1\n\n\ndef f(): ...\n", "defined differently"),
        (
            "from datetime import datetime\n\nfrom .a import f\n",
            "import datetime\n\n\ndef f(): ...\n",
            "'datetime' is bound differently",
        ),
        (
            "from .a import f\nfrom .a import f as g\n\nif f:\n    LIMIT = 2\n",
            "LIMIT = 1\n\n\ndef f(): ...\n",
            "'LIMIT' is defined differently",
        ),
        ("from .a import f as g\nfrom .a import g as h\n", "def f(): ...\ndef g(): ...\n", "'g'"),
    ],
)
def test_name_collisions(tmp_path: Path, entry: str, other: str, message: str) -> None:
    fails(tmp_path, message, entry, a=other)


def test_same_import_in_two_modules_is_no_collision(tmp_path: Path) -> None:
    printed = output(
        tmp_path,
        "from pathlib import Path\nfrom .a import NAME\n\nprint(Path(NAME).name)\n",
        a="from pathlib import Path\n\nNAME = Path('x/y').as_posix()\n",
    )
    assert printed == "y"


def test_main_guard_of_an_inlined_module_is_dropped(tmp_path: Path) -> None:
    guard = 'if __name__ == "__main__":\n    print("{}")\n'
    printed = output(
        tmp_path,
        "from .a import X\n\n" + guard.format("entry"),
        a="X = 1\n\n" + guard.format("a"),
    )
    assert printed == "entry"


def built_with(root: Path, function: str) -> None:
    """Build a hook whose body also has ``function``, which nothing calls."""
    body = (
        "from __future__ import annotations\n\nfrom agent_hook_kit import Hook, Stop\n\n"
        'hook = Hook("demo")\n\n\n@hook.stop()\ndef done(event: Stop) -> None:\n    return None\n'
    )
    build(kit_project(root, f"{body}\n\n{function}"))


def test_undefined_name_is_found(tmp_path: Path) -> None:
    with pytest.raises(BuildError, match="F821"):
        built_with(tmp_path, "def f():\n    print(nothing_defines_this)\n")


def test_syntax_newer_than_the_oldest_python(tmp_path: Path) -> None:
    built_with(tmp_path / "ok", "def f(x):\n    match x:\n        case _:\n            pass\n")
    with pytest.raises(BuildError, match="type"):
        built_with(tmp_path / "a", "type Name = str\n")
    # Nested quotes are fixed by the formatter; a backslash in the braces cannot be.
    built_with(tmp_path / "b", "def f(d):\n    return f'{d['a']}'\n")
    with pytest.raises(BuildError, match="Python 3.11"):
        built_with(tmp_path / "c", "def f():\n    return f\"{'\\n'.join([])}\"\n")


def test_declared_package_may_be_imported(tmp_path: Path) -> None:
    block = '# /// script\n# dependencies = ["PyYAML>=6.0"]\n# ///\n'
    entry = Entry(
        tmp_path / FOLDER / "__entry__.py",
        HEAD + "import json\nimport yaml\n\nV = (json, yaml)\n",
        allowed=frozenset({import_name("PyYAML>=6.0")}),
        script_block=block,
        before_imports="GUARD = 1\n",
    )
    known = packages(tmp_path)
    text = render(entry, known)[0]
    check_contract(text, known)
    assert text.startswith(SHEBANG + block + '"""demo"""')
    assert text.index("GUARD = 1") < text.index("import json") < text.index("import yaml")


def test_import_name_of_a_dependency() -> None:
    assert import_name("My.Package[extra]>=1") == "my_package"
    with pytest.raises(BuildError, match="invalid dependency"):
        import_name(">=1")


CONTRACT = SHEBANG + '"""Doc."""\n'


@pytest.mark.parametrize(
    "text",
    [
        CONTRACT,
        SHEBANG + "'''Doc.'''\n",
        SHEBANG + '\n# /// script\n# dependencies = []\n# ///\n\n"""Doc."""\n',
        CONTRACT + "import os\nimport kit_hooks_extra\n",
    ],
)
def test_contract_accepts(tmp_path: Path, text: str) -> None:
    check_contract(text, packages(tmp_path))


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "must start with python3 shebang"),
        ('"""Doc."""\n', "must start with python3 shebang"),
        (SHEBANG + "import os\n", "must be followed by the entry docstring"),
        (SHEBANG + "# /// script\n# dependencies = []\n", "unterminated PEP 723"),
        (CONTRACT + "def f():\n    from . import x\n", "relative import left"),
        (CONTRACT + "from kit_hooks.a import x\n", "kit_hooks import left"),
        (CONTRACT + "if True:\n    import agent_hook_kit\n", "agent_hook_kit import left"),
    ],
)
def test_contract_rejects(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(BuildError, match=message):
        check_contract(text, packages(tmp_path))
