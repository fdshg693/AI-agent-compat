"""Flattening: what is merged, what is refused, and that the result really runs."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from agent_hook_kit.build import BuildError, build
from agent_hook_kit.build.builder import project_packages
from agent_hook_kit.build.inliner import check_contract, read_script_metadata
from helpers import SHEBANG, adapter_project, built_text, place

HEAD = SHEBANG + '"""demo"""\n\n'
PEP723 = '# /// script\n# requires-python = ">=3.11"\n# dependencies = ["PyYAML>=6.0"]\n# ///\n'
UV_SCRIPT = (
    "id: demo\ndescription: demo hook\nagents:\n  claude:\n    runner: uv-script\n"
    "    registrations: [{event: Stop}]\n"
)


def output(tmp_path: Path, entry: str, **modules: str) -> str:
    """Build ``entry`` with helper modules next to it, run it, and return what it prints."""
    files = {f"adapters/claude/{name}.py": text for name, text in modules.items()}
    project = adapter_project(tmp_path, {"adapters/claude/demo.py": HEAD + entry, **files})
    script = place(build(project), "claude/demo.py", tmp_path)
    result = subprocess.run([sys.executable, "-I", str(script)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def fails(tmp_path: Path, message: str, entry: str, **modules: str) -> None:
    with pytest.raises(BuildError, match=message):
        output(tmp_path, entry, **modules)


def test_modules_are_flattened_in_dependency_order(tmp_path: Path) -> None:
    printed = output(
        tmp_path,
        "from demo_hooks.adapters.claude.b import twice\n\nprint(twice(4))\n",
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
        ("from demo_hooks.adapters.claude import a", "a is a module"),
        ("import demo_hooks.adapters.claude.a", "import demo_hooks binds a module"),
        ("import demo_hooks.adapters.claude.a as a", "import demo_hooks binds a module"),
        ("import agent_hook_kit", "import agent_hook_kit binds a module"),
        ("from .a import *", r"instead of '\*'"),
        ("from .a import MISSING", "a.py does not define MISSING"),
        ("from .nothing import X", "cannot resolve module file"),
        ("import requests", "import requests is outside demo_hooks/"),
        ("from requests import get", "import requests is outside demo_hooks/"),
        ("def f():\n    import requests", "import requests is outside demo_hooks/"),
        ("def f():\n    from .a import X", "move it to module top level"),
        ("from agent_hook_kit.testing import HookTester", "not meant to be in a hook"),
        ("from agent_hook_kit.build import build", "not meant to be in a hook"),
        ("from .....outside import X", "cannot resolve module file|outside demo_hooks/"),
    ],
)
def test_imports_that_would_break_at_run_time(tmp_path: Path, line: str, message: str) -> None:
    fails(tmp_path, message, f"{line}\n", a="X = 1\n")


def test_undefined_name_is_found(tmp_path: Path) -> None:
    fails(tmp_path, "F821", "print(nothing_defines_this)\n")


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


def test_syntax_newer_than_the_oldest_python(tmp_path: Path) -> None:
    fails(tmp_path, "match", "match 1:\n    case _:\n        pass\n")
    # Nested quotes are fixed by the formatter; a backslash in the braces cannot be.
    assert output(tmp_path / "b", "d = {'a': 1}\nprint(f'{d['a']}')\n") == "1"
    fails(tmp_path / "c", "Python 3.9", "print(f\"{'\\n'.join([])}\")\n")


def test_pep723_dependency_may_be_imported(tmp_path: Path) -> None:
    entry = SHEBANG + PEP723 + '"""yaml demo"""\n\nimport json\nimport yaml\n\nV = (json, yaml)\n'
    metadata = read_script_metadata(entry)
    assert metadata is not None and metadata.import_names == {"yaml"}
    project = adapter_project(tmp_path, {"adapters/claude/demo.py": entry}, UV_SCRIPT)
    text = built_text(project)
    assert text.startswith(SHEBANG + PEP723 + '"""yaml demo"""')
    assert text.count("# /// script") == 1
    assert text.index("raise SystemExit(0)") < text.index("import yaml")
    record = build(project).records["demo", "claude"]
    assert (record["runner"], record["dependencies"]) == ("uv-script", ["PyYAML>=6.0"])


def test_pep723_block_and_uv_script_runner_go_together(tmp_path: Path) -> None:
    entry = {"adapters/claude/demo.py": SHEBANG + PEP723 + '"""yaml demo"""\n'}
    with pytest.raises(BuildError, match="must not have a PEP 723"):
        build(adapter_project(tmp_path / "a", entry))
    with pytest.raises(BuildError, match="requires a PEP 723"):
        build(adapter_project(tmp_path / "b", {"adapters/claude/demo.py": HEAD}, UV_SCRIPT))


def test_pep723_block_only_in_the_entry(tmp_path: Path) -> None:
    fails(tmp_path, "only the entry module", "from .a import X\n", a=PEP723 + "X = 1\n")


CONTRACT = SHEBANG + '"""Doc."""\n'


@pytest.mark.parametrize(
    "text",
    [
        CONTRACT,
        SHEBANG + "'''Doc.'''\n",
        SHEBANG + '\n# /// script\n# dependencies = []\n# ///\n\n"""Doc."""\n',
        CONTRACT + "import os\nimport demo_hooks_extra\n",
    ],
)
def test_contract_accepts(tmp_path: Path, text: str) -> None:
    check_contract(text, project_packages(adapter_project(tmp_path, {})))


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "must start with python3 shebang"),
        ('"""Doc."""\n', "must start with python3 shebang"),
        (SHEBANG + "import os\n", "must be followed by the entry docstring"),
        (SHEBANG + "# /// script\n# dependencies = []\n", "unterminated PEP 723"),
        (CONTRACT + "def f():\n    from . import x\n", "relative import left"),
        (CONTRACT + "from demo_hooks.a import x\n", "demo_hooks import left"),
        (CONTRACT + "if True:\n    import agent_hook_kit\n", "agent_hook_kit import left"),
    ],
)
def test_contract_rejects(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(BuildError, match=message):
        check_contract(text, project_packages(adapter_project(tmp_path, {})))
