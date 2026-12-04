#!/usr/bin/env python3
"""RST admonition directives become alerts; RST simple tables become Markdown tables.

`flyteplugins.union.sandbox` is written for Sphinx. Roles and literal blocks
were already converted, but two constructs reached the page as text:

1. Admonition directives. `.. warning::` rendered as that literal line above an
   ordinary paragraph, so the alpha warning read as body text.

2. Simple tables. The `====  ====` borders and every row ran together into one
   paragraph.

Run standalone or under pytest:
    uv run tests/test_api_docstring_rst_directives.py
    uv run pytest tests/test_api_docstring_rst_directives.py
"""

import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "api_generator"))

from lib.parser.docstring import (  # noqa: E402
    convert_rst_admonitions,
    convert_rst_simple_tables,
    parse_docstring,
    render_module_docstring,
)


def _doc(text: str) -> str:
    return textwrap.dedent(text).strip("\n")


# --- Admonition directives ----------------------------------------------------

def test_a_directive_becomes_a_mkdocs_admonition():
    doc = ".. warning::\n\n   **Alpha.** This API can change."
    assert convert_rst_admonitions(doc) == "!!! warning\n\n    **Alpha.** This API can change."


def test_a_module_docstring_directive_renders_as_an_alert():
    out = render_module_docstring(_doc('''
        Sandboxes.

        .. warning::

           **Alpha.** This API can change.

           Sandboxes need microVM nodes.

        What a sandbox is
        -----------------
    '''))
    assert out == _doc('''
        Sandboxes.

        > [!WARNING]
        > **Alpha.** This API can change.
        >
        > Sandboxes need microVM nodes.

        What a sandbox is
        -----------------
    ''')


def test_text_on_the_directive_line_opens_the_body():
    doc = ".. note:: Mind the gap.\n   It is wide."
    assert convert_rst_admonitions(doc) == "!!! note\n\n    Mind the gap.\n\n    It is wide."


def test_a_directive_with_only_inline_text():
    assert convert_rst_admonitions(".. tip:: Use a cache.") == "!!! tip\n\n    Use a cache."


def test_an_rst_only_kind_maps_to_the_alert_that_renders_the_same():
    assert convert_rst_admonitions(".. attention::\n\n   Look.").startswith("!!! warning\n")
    assert convert_rst_admonitions(".. important::\n\n   Look.").startswith("!!! note\n")


def test_the_body_ends_where_the_indentation_does():
    doc = ".. note::\n\n   Inside.\n\nOutside."
    assert convert_rst_admonitions(doc) == "!!! note\n\n    Inside.\n\nOutside."


def test_a_directive_in_a_list_item_stays_in_the_item():
    doc = "- First.\n\n  .. note::\n\n     Inside.\n\n- Second."
    assert convert_rst_admonitions(doc) == "- First.\n\n  !!! note\n\n      Inside.\n\n- Second."


def test_a_directive_that_is_not_an_admonition_is_left_alone():
    for doc in (".. code-block:: python\n\n   x = 1", ".. deprecated:: 1.2\n   Use y."):
        assert convert_rst_admonitions(doc) == doc


def test_a_directive_inside_a_fence_is_left_alone():
    doc = "```rst\n.. note::\n\n   Inside.\n```"
    assert convert_rst_admonitions(doc) == doc


def test_parse_docstring_renders_a_directive_in_the_description():
    info = parse_docstring(_doc('''
        Commit the disk.

        .. note::

           Nothing is committed for you.

        Args:
            name: The volume's name.
    '''), source=None)
    assert "> [!NOTE]\n> Nothing is committed for you." in info["docstring"]
    assert info["params"]["name"]["doc"] == "The volume's name."


# --- Simple tables ------------------------------------------------------------

TABLE = _doc('''
    ============================  ===============================
    You want to                   Call
    ============================  ===============================
    Get a sandbox                 ``async with env.session(name) as sb``
    Stream a command's output     ``p = await sb.start(cmd)``; ``async for line in p.stdout``
    ============================  ===============================
''')


def test_a_simple_table_becomes_a_markdown_table():
    assert convert_rst_simple_tables(TABLE) == _doc('''
        | You want to | Call |
        |-|-|
        | Get a sandbox | ``async with env.session(name) as sb`` |
        | Stream a command's output | ``p = await sb.start(cmd)``; ``async for line in p.stdout`` |
    ''')


def test_text_around_a_table_is_kept():
    out = convert_rst_simple_tables(f"Before.\n\n{TABLE}\n\nAfter.")
    assert out.startswith("Before.\n\n| You want to | Call |\n")
    assert out.endswith("`` |\n\nAfter.")


def test_a_table_without_a_header_gets_an_empty_one():
    doc = "=====  =====\nTrue   False\nFalse  True\n=====  ====="
    assert convert_rst_simple_tables(doc) == "|  |  |\n|-|-|\n| True | False |\n| False | True |"


def test_a_row_with_a_blank_first_cell_continues_the_row_above():
    doc = _doc('''
        =====  ==============
        Name   Meaning
        =====  ==============
        keep   How long a pause
               is kept.
        grace  Seconds to wait.
        =====  ==============
    ''')
    assert convert_rst_simple_tables(doc).split("\n")[2:] == [
        "| keep | How long a pause is kept. |",
        "| grace | Seconds to wait. |",
    ]


def test_a_pipe_in_a_cell_is_escaped():
    doc = "=====  =====\nA      B\n=====  =====\na | b  c\n=====  ====="
    assert "| a \\| b | c |" in convert_rst_simple_tables(doc)


def test_an_indented_table_keeps_its_indentation():
    doc = "- Modes:\n\n  ===  ===\n  A    B\n  ===  ===\n  1    2\n  ===  ==="
    assert convert_rst_simple_tables(doc) == "- Modes:\n\n  | A | B |\n  |-|-|\n  | 1 | 2 |"


def test_a_lone_border_is_left_alone():
    doc = "Result\n====== ======\n\nNot a table."
    assert convert_rst_simple_tables(doc) == doc


def test_a_setext_heading_is_not_a_table():
    doc = "Quick start\n===========\n\nText."
    assert convert_rst_simple_tables(doc) == doc


def test_a_table_inside_a_fence_is_left_alone():
    doc = "```\n===  ===\nA    B\n===  ===\n```"
    assert convert_rst_simple_tables(doc) == doc


def test_module_docstring_gets_tables_converted():
    out = render_module_docstring(f"A module.\n\n{TABLE}\n")
    assert "| You want to | Call |\n|-|-|\n| Get a sandbox |" in out
    assert "====" not in out


if __name__ == "__main__":
    failures = 0
    for key, fn in sorted(dict(globals()).items()):
        if not key.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            print(f"ok   {key}")
        except AssertionError as exc:
            failures += 1
            print(f"FAIL {key}: {exc}")
    print(f"\n{failures} failure(s)")
    sys.exit(1 if failures else 0)
