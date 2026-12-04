import ast
import inspect
import json
import re
import textwrap
from typing import TypedDict, Optional

from lib.ptypes import ParamDict, ParamInfo
from lib.parser.visibility import strip_meta_fields


# Google-style section headers → internal section names
_GOOGLE_SECTIONS = {
    "Args:": "args",
    "Arguments:": "args",
    "Attributes:": "args",
    "Returns:": "returns",
    "Return:": "returns",
    "Raises:": "raises",
    "Note:": "notes",
    "Notes:": "notes",
    "Example:": "examples",
    "Examples:": "examples",
}

# Sphinx return-like directives
_SPHINX_RETURNS = ["return", "rcode", "result", "rtype"]

# A Google section header sitting alone on its line, at any indentation.
_SECTION_HEADER_RE = re.compile(
    r"^(?P<indent> *)(?:%s) *$" % "|".join(re.escape(k) for k in _GOOGLE_SECTIONS)
)

# Sphinx cross-reference roles, e.g. :class:`~pkg.mod.Name` or :func:`name`.
#
# The domain prefix is matched GENERICALLY (any lowercase domain), not as a list.
# It was `(?:py:)?`, which accepted the `py` domain only -- so `:std:ref:` matched
# just its `:ref:` tail and left an orphaned `:std` in reader-facing prose, 30 times
# across the v1 reference (`:std:ref:` x29, `:std:doc:` x1). Enumerating `py|std`
# would fix those two and re-break on the next domain (`c`, `cpp`, `js`, `rst`, or a
# project-defined one), which is the same shape of bug twice. Matching any domain
# cannot regress that way, and a false positive is harmless: the role names below
# still have to match, and the result is a code span either way.
_RST_ROLE_RE = re.compile(
    r":(?:[a-z]+:)?(?:class|func|meth|mod|attr|exc|obj|data|const|term|ref|doc):`([^`]+)`"
)

# An explicit RST role title: :class:`Some Title <pkg.mod.Name>`
_RST_EXPLICIT_TITLE_RE = re.compile(r"^(?P<title>.*?)\s*<(?P<target>[^>]+)>$")

# A MkDocs admonition marker: !!! type "optional title". The title is usually
# quoted but not always, so take the rest of the line and unquote it.
_ADMONITION_RE = re.compile(r"^ *!!!\s+(?P<kind>[\w-]+)\s*(?P<title>.*?)\s*$")

# MkDocs admonition type -> the GitHub-style alert the docs theme renders.
_ADMONITION_ALERTS = {
    "warning": "WARNING",
    "caution": "WARNING",
    "danger": "WARNING",
    "deprecated": "WARNING",
    "failure": "WARNING",
    "note": "NOTE",
    "info": "NOTE",
    "version-added": "NOTE",
    "version-changed": "NOTE",
    "abstract": "TIP",
    "tip": "TIP",
    "hint": "TIP",
    "success": "TIP",
}

# An RST admonition directive, with optional text on the same line:
# `.. warning::` or `.. note:: Mind the gap.`. Maps to the MkDocs type above
# that renders the same way.
_RST_ADMONITIONS = {
    "attention": "warning",
    "caution": "caution",
    "danger": "danger",
    "error": "failure",
    "hint": "hint",
    "important": "note",
    "note": "note",
    "tip": "tip",
    "warning": "warning",
}
_RST_ADMONITION_RE = re.compile(
    r"^(?P<indent> *)\.\. +(?P<kind>%s)::(?: +(?P<inline>\S.*?))? *$" % "|".join(_RST_ADMONITIONS),
    re.IGNORECASE,
)

# The border of an RST simple table: two or more runs of `=` separated by spaces.
_RST_TABLE_BORDER_RE = re.compile(r"^ *=+(?: +=+)+ *$")

# Types whose body is normally a fenced code block. A blockquote would swallow
# the fence, so these get a bold lead-in and keep the body as real Markdown.
_ADMONITION_LEADINS = {
    "example": "Example",
    "quote": "Quote",
}


def dedent_nested_sections(docstring: str) -> str:
    """
    Re-align a docstring whose body sits one indentation level below its summary.

    ``functools.wraps``-style wrappers build a docstring by prepending a summary
    line to another function's ``__doc__``. The borrowed body keeps its original
    source indentation on every line but the first, and ``inspect.cleandoc``
    cannot strip it because that first line already sits at column 0. The Google
    section headers then never appear at base indentation, so ``Args:`` and
    ``Returns:`` are never parsed: the parameter table is emitted with empty
    descriptions and the prose renders as an indented code block.

    When every Google section header is indented, shift the indented block back
    to the left by that amount. A docstring whose headers already sit at base
    indentation is returned unchanged.
    """
    lines = docstring.split("\n")
    indents = [
        len(m.group("indent"))
        for m in (_SECTION_HEADER_RE.match(line) for line in lines)
        if m
    ]
    if not indents:
        return docstring

    shift = min(indents)
    if shift <= 0:
        return docstring

    prefix = " " * shift
    return "\n".join(
        line[shift:] if line.startswith(prefix) else line for line in lines
    )


# A free-form section header alone on its line: "Restarts and retries:". One
# trailing colon only -- "Usage::" opens an RST literal block, which is code.
_CUSTOM_HEADER_RE = re.compile(r"^[A-Za-z].*[^:\s]:$")

# A body line that reads as code: a decorator, a doctest prompt, a bare
# ellipsis, a def/class/async statement, an import, or an assignment.
_CODE_LINE_RE = re.compile(
    r"^(?:@[A-Za-z_]|>>>|\.\.\.$"
    r"|(?:async\s+)?def\s+\w+\s*\(|class\s+\w+\s*[:(]|async\s+(?:with|for)\s"
    r"|(?:from\s+[\w.]+\s+)?import\s+[\w.]+(?:\s*,\s*[\w.]+)*(?:\s+as\s+\w+)?$"
    r"|[A-Za-z_][\w.]*(?:\[[^\]]*\])?\s*=[^=])"
)

# Two cells of a column-aligned diagram: text, a run of spaces, text.
_ALIGNED_RE = re.compile(r"\S {3,}\S")

# One "name: description" entry, as in a See Also or Type Parameters body.
_NAME_DESC_RE = re.compile(r"^(?P<name>[A-Za-z_][\w.]*(?:\(\))?):\s+(?P<desc>\S.*)$")

# A list-item marker and its padding; the item's text starts where this ends.
# RST enumerators count too: `#.` (auto-numbered), `a.`, `(1)`.
_LIST_ITEM_RE = re.compile(r"^ *(?:[-*+]|(?:\d+|#|[A-Za-z])[.)]|\(\d+\)) +")

# A Sphinx field (`:param x:`, `:returns:`). The section parser reads every
# line after one as that field's continuation.
_SPHINX_FIELD_RE = re.compile(r"^:[a-z]+")


def _is_python(code: str) -> bool:
    try:
        compile(code, "<docstring>", "exec",
                flags=ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
        return True
    except SyntaxError:
        return False


def _looks_like_python(code: str) -> bool:
    """Parses, or has a line only code has -- `f(a=1, ...)` placeholders don't parse."""
    return _is_python(code) or any(
        _CODE_LINE_RE.match(line.strip()) for line in code.split("\n")
    )


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def convert_rst_literal_blocks(text: str) -> str:
    """
    Turn RST literal blocks into fenced code.

    In RST, a paragraph ending in ``::`` followed by a blank line and an
    indented block marks that block as code::

        Typical use::

            from flyte.remote import Task

    Markdown has no such marker: the ``::`` reaches the reader verbatim and the
    block becomes an unhighlighted indented code block -- or, inside a list
    item, where four spaces are not enough to open one, a single run-on line
    of prose. Fence the block instead, at the column the paragraph's text
    starts on so a block inside a list item stays inside it, tagged ``python``
    when it reads as Python (see ``_looks_like_python``).

    The marker follows RST: ``text::`` keeps one colon, ``text ::`` loses
    both, and a line that is only ``::`` is dropped. ``.. directive::`` lines
    are not literal blocks and are left alone.
    """
    lines = text.split("\n")
    out: list[str] = []
    in_fence = False
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
        elif (
            not in_fence
            and stripped.endswith("::")
            and not stripped.startswith("..")
            and i + 2 < len(lines)
            and not lines[i + 1].strip()
        ):
            item = _LIST_ITEM_RE.match(line)
            col = item.end() if item else _indent(line)
            end = i + 2
            while end < len(lines) and (not lines[end].strip() or _indent(lines[end]) > col):
                end += 1
            while end > i + 2 and not lines[end - 1].strip():
                end -= 1
            if end > i + 2:
                code = textwrap.dedent("\n".join(lines[i + 2:end]))
                pad = " " * col
                lead = line.rstrip()[:-2]
                if lead.strip():
                    out += [lead.rstrip() if lead.endswith(" ") else lead + ":", ""]
                out.append(pad + "```" + ("python" if _looks_like_python(code) else ""))
                out += [pad + c if c.strip() else "" for c in code.split("\n")]
                out.append(pad + "```")
                i = end
                continue
        out.append(line)
        i += 1
    return "\n".join(out)


def _body_is_code(body: list[str]) -> bool:
    """Whether a dedented section body is code or a diagram rather than prose."""
    if _is_python("\n".join(body)):
        return True

    in_fence = False
    for line in body:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
        elif not in_fence and (_CODE_LINE_RE.match(stripped) or _ALIGNED_RE.search(stripped)):
            return True
    return False


def _render_section_body(body: list[str]) -> list[str]:
    """Turn an all-`name: description` body into a list; leave prose as is."""
    entries = [line for line in body if line and not line[0].isspace()]
    if not all(_NAME_DESC_RE.match(line) for line in entries):
        return body
    out = []
    for line in body:
        m = _NAME_DESC_RE.match(line)
        if m:
            out.append(f"- `{m.group('name')}`: {m.group('desc')}")
        else:
            out.append(f"  {line.strip()}" if line.strip() else "")
    return out


def render_custom_sections(docstring: str) -> str:
    """
    Render free-form Google-style sections as Markdown instead of code.

    Authors use section headers beyond the ones the parser knows, with the
    body indented beneath them::

        Restarts and retries:
            A clustered task can start over at three levels.

    Left alone, the indent makes Markdown render the body as an indented code
    block, so lists, emphasis, inline code and nested fences reach the reader
    as literal text. Dedent the body and make the header a bold lead-in -- the
    shape ``**Example:**`` already has. A body of ``name: description`` lines
    becomes a list, since dedenting alone would run the entries together.

    The rule is RST's: a header followed *directly* by an indented block is a
    definition, i.e. prose. A header, a blank line, then an indented block is a
    literal block (code), and is left alone, as is a header glued to the
    paragraph above it. So is a body that is code anyway -- see
    ``_body_is_code`` -- because dedenting would destroy it. Known Google
    sections are skipped: the section parser owns them. RST literal blocks
    nested in the body are fenced on the way through.

    The first line is the summary, never a header. Everything from the first
    Sphinx field on is left alone: the parser folds it into that field's
    description, which ends up in a table cell.
    """
    lines = docstring.split("\n")
    out: list[str] = []
    in_fence = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if not in_fence and _SPHINX_FIELD_RE.match(line):
            out += lines[i:]
            break
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif (
            not in_fence
            and _CUSTOM_HEADER_RE.match(line)
            and line.strip() not in _GOOGLE_SECTIONS
            and any(prev.strip() for prev in out)
            and not out[-1].strip()
            and i + 1 < len(lines)
            and lines[i + 1].strip()
            and lines[i + 1][0].isspace()
        ):
            end = i + 1
            while end < len(lines) and (not lines[end].strip() or lines[end][0].isspace()):
                end += 1
            while not lines[end - 1].strip():
                end -= 1
            # Fence literal blocks first, so code nested in prose is not
            # mistaken for a body that is code throughout.
            body = convert_rst_literal_blocks(
                textwrap.dedent("\n".join(lines[i + 1:end]))
            ).split("\n")
            if not _body_is_code(body):
                out += [f"**{line.strip()}**", ""] + _render_section_body(body)
                i = end
                continue
        out.append(line)
        i += 1
    return "\n".join(out)


def convert_rst_roles(text: str) -> str:
    """
    Turn Sphinx cross-reference roles into plain Markdown code spans.

    Docstrings written for Sphinx reference other objects with roles such as
    ``:class:`~pkg.mod.Name```. Nothing downstream understands them, so they
    reach the site verbatim and render as the literal text ``:class:`Name```.
    A code span is the right target: the docs site autolinks backticked
    identifiers to their API reference using the generated linkmaps.

    RST display semantics are preserved -- a leading ``~`` means "show only the
    last dotted component", and an explicit ``Title <target>`` wins over the
    target. Code fences are left alone.
    """
    def replace(match: re.Match) -> str:
        target = match.group(1).strip()

        explicit = _RST_EXPLICIT_TITLE_RE.match(target)
        if explicit:
            return f"`{explicit.group('title').strip()}`"

        if target.startswith("~"):
            target = target.lstrip("~").split(".")[-1]
        return f"`{target}`"

    out = []
    in_fence = False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            out.append(line)
        elif in_fence:
            out.append(line)
        else:
            out.append(_RST_ROLE_RE.sub(replace, line))
    return "\n".join(out)


def convert_rst_admonitions(text: str) -> str:
    """
    Rewrite RST admonition directives as MkDocs admonitions.

    A docstring written for Sphinx marks a callout with a directive::

        .. warning::

           **Alpha.** This API can change in any release.

    Markdown has no directive syntax, so the ``.. warning::`` line reaches the
    page as literal text above an ordinary paragraph. Emit the MkDocs form
    (``!!! warning`` over a four-space body) and let
    ``format_three_exclamation_notes`` turn it into the alert the theme renders,
    so both spellings share one rendering.

    Text on the directive line is the body's first paragraph, as in RST. The
    body is every following line indented past the directive. Directives that
    are not admonitions (``.. code-block::``, ``.. deprecated:: 1.2``) and
    anything inside a code fence are left alone.
    """
    lines = text.split("\n")
    out: list[str] = []
    in_fence = False
    i = 0
    while i < len(lines):
        line = lines[i]
        match = None if in_fence else _RST_ADMONITION_RE.match(line)
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if not match:
            out.append(line)
            i += 1
            continue

        col = len(match.group("indent"))
        end = i + 1
        while end < len(lines) and (not lines[end].strip() or _indent(lines[end]) > col):
            end += 1
        while end > i + 1 and not lines[end - 1].strip():
            end -= 1
        body = textwrap.dedent("\n".join(lines[i + 1:end])).strip("\n")
        inline = match.group("inline")
        if inline:
            body = f"{inline}\n\n{body}" if body else inline

        pad = " " * col
        out += [pad + "!!! " + _RST_ADMONITIONS[match.group("kind").lower()], ""]
        out += [pad + "    " + b if b.strip() else "" for b in body.split("\n")]
        i = end
    return "\n".join(out)


def _simple_table_cells(line: str, starts: list[int]) -> list[str]:
    """Split one row of an RST simple table at the columns its border marks."""
    bounds = starts[1:] + [None]
    return [line[a:b].strip() for a, b in zip(starts, bounds)]


def convert_rst_simple_tables(text: str) -> str:
    """
    Turn RST simple tables into Markdown tables.

    A simple table draws its columns with rows of ``=``::

        ==========  ====================
        You want    Call
        ==========  ====================
        A sandbox   ``env.session(name)``
        ==========  ====================

    Markdown reads the borders as text and runs every row into one paragraph.
    The first border fixes the column positions. With three borders the rows
    between the first two are the header; with two there is none, and the
    Markdown header row is left empty. A row whose first cell is blank
    continues the row above it, as in RST. Tables inside a code fence are left
    alone, and so is a lone border with no closing one.
    """
    lines = text.split("\n")
    out: list[str] = []
    in_fence = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if in_fence or not _RST_TABLE_BORDER_RE.match(line):
            out.append(line)
            i += 1
            continue

        # The table runs to the last border before a blank line that follows one.
        borders = [i]
        end = i + 1
        while end < len(lines):
            if _RST_TABLE_BORDER_RE.match(lines[end]):
                borders.append(end)
            elif not lines[end].strip() and borders[-1] == end - 1 and len(borders) > 1:
                break
            end += 1
        if len(borders) < 2:
            out.append(line)
            i += 1
            continue
        last = borders[-1]

        starts = [m.start() for m in re.finditer(r"=+", line)]
        header_end = borders[1] if len(borders) > 2 else i
        rows: list[tuple[bool, list[str]]] = []
        for n in range(i + 1, last):
            if n in borders or not lines[n].strip():
                continue
            cells = _simple_table_cells(lines[n], starts)
            is_header = n < header_end
            if not cells[0] and rows and rows[-1][0] == is_header:
                previous = rows[-1][1]
                rows[-1] = (is_header, [f"{p} {c}".strip() for p, c in zip(previous, cells)])
            else:
                rows.append((is_header, cells))

        pad = " " * _indent(line)
        header = [cells for is_header, cells in rows if is_header]
        body = [cells for is_header, cells in rows if not is_header]
        if len(header) != 1:
            # No header, or several header rows: Markdown allows exactly one.
            body = header + body
            header = [[""] * len(starts)]

        def render(cells: list[str]) -> str:
            return pad + "| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |"

        out.append(render(header[0]))
        out.append(pad + "|" + "-|" * len(starts))
        out += [render(cells) for cells in body]
        i = last + 1
    return "\n".join(out)


class DocstringInfo(TypedDict):
    docstring: str
    params: ParamDict
    return_doc: Optional[str]
    raises: Optional[list]
    notes: Optional[str]
    examples: Optional[str]


def parse_docstring(docstring: str | None, source) -> Optional[DocstringInfo]:
    if not docstring:
        return None

    if "See help(type(self)) for accurate signature." in docstring:
        return None

    try:
        method_decl = f"{source.__name__}{inspect.signature(source)}"
        if method_decl.startswith(docstring):
            return None
    except:
        pass

    # Normalize indentation: handles docstrings where the first line is on
    # the same line as """ (no indent) but continuation lines are indented.
    docstring = inspect.cleandoc(docstring)

    # Drop Sphinx `:meta ...:` directives (see lib/parser/visibility.py)
    docstring = strip_meta_fields(docstring)

    # Pull a wrapper-borrowed body back to the base indentation so its
    # Args:/Returns: sections are visible to the section parser below.
    docstring = dedent_nested_sections(docstring)

    # Convert RST-style "Example::" to Google-style "Example:" so the
    # section parser picks it up. Also handles "Examples::".
    docstring = re.sub(r'^(\s*Examples?)::', r'\1:', docstring, flags=re.MULTILINE)

    # Dedent free-form sections ("Restarts and retries:") so their bodies
    # render as Markdown rather than as indented code blocks.
    docstring = render_custom_sections(docstring)

    # Turn Sphinx cross-reference roles into Markdown code spans. Runs before
    # the admonition pass, while code fences are still at the line start.
    docstring = convert_rst_roles(docstring)

    # RST admonition directives and simple tables, which Markdown reads as text.
    docstring = convert_rst_simple_tables(convert_rst_admonitions(docstring))

    # Removes the special !!!! notes
    docstring = format_three_exclamation_notes(docstring)

    lines = docstring.split("\n")

    result = DocstringInfo(
        docstring="", params={}, return_doc=None, raises=None, notes=None, examples=None
    )

    sphinx_param = None     # Current Sphinx :param: being accumulated
    section = None          # Active Google section: "args", "returns", "raises", "notes"
    leading_spaces = -1     # Docstring base indentation
    section_indent = -1     # Content indentation within a Google section
    cont_indent = -1        # Further indentation for continuation lines
    args_param = None       # Current Args parameter name
    raises_entry = None     # Current Raises entry dict

    for line in lines:
        # Determine base indentation from first non-empty line
        if leading_spaces == -1:
            if line.strip() == "":
                continue
            leading_spaces = len(line) - len(line.lstrip())

        line = line[leading_spaces:]
        stripped = line.strip()
        at_base = bool(stripped) and not line[0:1].isspace()

        # Non-empty line at base indentation exits any active Google section
        if section is not None and at_base:
            section = None
            section_indent = -1
            cont_indent = -1
            args_param = None
            raises_entry = None

        # Check for Google-style section header
        if at_base and stripped in _GOOGLE_SECTIONS:
            section = _GOOGLE_SECTIONS[stripped]
            section_indent = -1
            cont_indent = -1
            args_param = None
            raises_entry = None
            sphinx_param = None
            continue

        # --- Inside a Google section ---

        if section == "args":
            if not stripped:
                continue
            if section_indent == -1:
                section_indent = len(line) - len(line.lstrip())
            content = line[section_indent:]

            if not content[0:1].isspace():
                # New parameter: "name: desc" or "name (type): desc"
                colon = content.find(":")
                if colon < 0:
                    continue
                name_part = content[:colon].strip()
                desc_part = content[colon + 1:].strip()

                param_type = None
                if "(" in name_part and name_part.endswith(")"):
                    paren = name_part.rfind("(")
                    args_param = name_part[:paren].strip()
                    param_type = name_part[paren + 1:-1].strip()
                else:
                    args_param = name_part

                result["params"][args_param] = ParamInfo(
                    name=args_param, doc=desc_part, type=param_type,
                    default=None, kind=None,
                )
                cont_indent = -1
            elif args_param:
                # Continuation of previous param description
                if cont_indent == -1:
                    cont_indent = len(content) - len(content.lstrip())
                text = content[cont_indent:]
                p = result["params"][args_param]
                p["doc"] = (p["doc"] + "\n" + text) if p["doc"] else text
            continue

        if section == "returns":
            if section_indent == -1:
                if not stripped:
                    continue  # Skip leading blanks
                section_indent = len(line) - len(line.lstrip())
            content = line[section_indent:] if section_indent > 0 else line
            if result["return_doc"] is not None:
                result["return_doc"] += "\n" + content
            else:
                result["return_doc"] = content
            continue

        if section == "raises":
            if not stripped:
                continue
            if section_indent == -1:
                section_indent = len(line) - len(line.lstrip())
            content = line[section_indent:]

            if not content[0:1].isspace():
                # New entry: "ExceptionType: description"
                colon = content.find(":")
                if colon >= 0:
                    exc = content[:colon].strip()
                    doc = content[colon + 1:].strip()
                else:
                    exc = content.strip()
                    doc = ""
                raises_entry = {"exception": exc, "doc": doc}
                if result["raises"] is None:
                    result["raises"] = []
                result["raises"].append(raises_entry)
                cont_indent = -1
            elif raises_entry:
                if cont_indent == -1:
                    cont_indent = len(content) - len(content.lstrip())
                text = content[cont_indent:]
                raises_entry["doc"] = (
                    (raises_entry["doc"] + " " + text) if raises_entry["doc"] else text
                )
            continue

        if section == "notes":
            if section_indent == -1:
                if not stripped:
                    continue  # Skip leading blanks
                section_indent = len(line) - len(line.lstrip())
            content = line[section_indent:] if section_indent > 0 else line
            if result["notes"] is not None:
                result["notes"] += "\n" + content
            else:
                result["notes"] = content
            continue

        if section == "examples":
            if section_indent == -1:
                if not stripped:
                    continue  # Skip leading blanks
                section_indent = len(line) - len(line.lstrip())
            content = line[section_indent:] if section_indent > 0 else line
            if result["examples"] is not None:
                result["examples"] += "\n" + content
            else:
                result["examples"] = content
            continue

        # --- No Google section: Sphinx directives and regular text ---

        # Sphinx :return:/:rtype: etc.
        sphinx_return = False
        for r in _SPHINX_RETURNS:
            prefix = f":{r}:"
            if stripped.startswith(prefix):
                result["return_doc"] = stripped[len(prefix):].strip()
                sphinx_param = None
                sphinx_return = True
                break
        if sphinx_return:
            continue

        # Sphinx :raises ExcType: description
        if stripped.startswith(":raises"):
            rest = stripped[len(":raises"):].lstrip()
            if rest.startswith(":"):
                exc, doc = "", rest[1:].strip()
            else:
                colon = rest.find(":")
                if colon >= 0:
                    exc = rest[:colon].strip()
                    doc = rest[colon + 1:].strip()
                else:
                    exc, doc = rest.strip(), ""
            if result["raises"] is None:
                result["raises"] = []
            result["raises"].append({"exception": exc, "doc": doc})
            sphinx_param = None
            continue

        # Sphinx :param name: description
        if stripped.startswith(":param"):
            parts = stripped.split(":")
            name = parts[1].strip().replace("param ", "")
            doc = parts[2].strip() if len(parts) > 2 else ""
            sphinx_param = name
            result["params"][name] = ParamInfo(
                name=name, doc=doc, type=None, default=None, kind=None,
            )
            continue

        # Continuation of Sphinx :param:
        if sphinx_param:
            if not stripped.startswith(":"):
                p = result["params"][sphinx_param]
                p["doc"] = (p["doc"] + "\n" + stripped) if p["doc"] else stripped
                continue
            else:
                sphinx_param = None

        # Regular text → docstring
        result["docstring"] += line + "\n"

    # After section extraction, so Example:: (rewritten above to feed the
    # Examples section) and code inside Args descriptions are left alone.
    result["docstring"] = convert_rst_literal_blocks(result["docstring"])

    return result


def render_module_docstring(docstring: str | None) -> str | None:
    """
    Apply the text cleanup ``parse_docstring`` does to a module docstring.

    A module docstring is written to its page whole: nothing extracts its
    sections into tables. It still needs the same rewrites -- free-form
    sections, RST roles, admonitions, tables -- or it renders indented sections as
    code and roles as literal ``:class:`` text. It skips the ``Example::``
    rewrite, which exists only to feed section extraction; its literal blocks
    are fenced instead.
    """
    if not docstring:
        return docstring
    docstring = inspect.cleandoc(docstring)
    docstring = strip_meta_fields(docstring)
    docstring = dedent_nested_sections(docstring)
    docstring = render_custom_sections(docstring)
    docstring = convert_rst_roles(docstring)
    docstring = convert_rst_simple_tables(convert_rst_admonitions(docstring))
    docstring = format_three_exclamation_notes(docstring)
    return convert_rst_literal_blocks(docstring)


def test_parse_params():
    test = """
    Call this with any Encoder or Decoder to register it with the\
          flytekit type system. If your handler does not\nspecify a protocol (e.g.\
          s3, gs, etc.) field, then\n\n:param h: The StructuredDatasetEncoder or\
          StructuredDatasetDecoder you wish to register with this transformer.\n\
          :param default_for_type: If set, when a user returns from a task an instance\
          of the dataframe the handler\n  handles, e.g. ``return pd.DataFrame(...)``,\
          not wrapped around the ``StructuredDataset`` object, we will\n  use this\
          handler's protocol and format as the default, effectively saying that\
          this handler will be called.\n  Note that this shouldn't be set if your\
          handler's protocol is None, because that implies that your handler\n \
          is capable of handling all the different storage protocols that flytekit's\
          data persistence layer is aware of.\n  In these cases, the protocol is\
          determined by the raw output data prefix set in the active context.\n\
          :param override: Override any previous registrations. If default_for_type\
          is also set, this will also override\n  the default.\n:param default_format_for_type:\
          Unlike the default_for_type arg that will set this handler's format and\
          storage\n  as the default, this will only set the format. Error if already\
          set, unless override is specified.\n:param default_storage_for_type: Same\
          as above but only for the storage format. Error if already set,\n  unless\
          override is specified.
    """
    print(json.dumps(parse_docstring(test, source=None), indent=2))


def test_parse_args():
    doc_with_args = """
    This class is used to specify the docker image that will be used to run the task.

    Args:
        name: name of the image.
        python_version: python version of the image. Use default python in the base image if None.
        builder: Type of plugin to build the image. Use envd by default.
        source_root: source root of the image.
        env: environment variables of the image.
        registry: registry of the image.
        pip_secret_mounts: Specify a list of tuples to mount secret for pip install. Each tuple should contain the path to
            the secret file and the mount path. For example, [(".gitconfig", "/etc/gitconfig")]. This is experimental and
            the interface may change in the future. Configuring this should not change the built image.
        pip_extra_args: Specify one or more extra pip install arguments as a space-delimited string
        registry_config: Specify the path to a JSON registry config file
        source_copy_mode: This option allows the user to specify which source files to copy from the local host, into the image.
            Not setting this option means to use the default flytekit behavior. The default behavior is:
                - if fast register is used, source files are not copied into the image (because they're already copied
                  into the fast register tar layer).
                - if fast register is not used, then the LOADED_MODULES (aka 'auto') option is used to copy loaded
                  Python files into the image.

            If the option is set by the user, then that option is of course used.
        copy: List of files/directories to copy to /root. e.g. ["src/file1.txt", "src/file2.txt"]
        python_exec: Python executable to use for install packages
    """
    print(json.dumps(parse_docstring(doc_with_args, source=None), indent=2))


def test_parse_google_sections():
    doc = """
    Open a file for reading or writing.

    Args:
        mode: The mode to open the file in (default: 'rb').
        block_size: Size of blocks for reading in bytes.

    Returns:
        An async file-like object that can be used with async read/write operations.

    Raises:
        ValueError: If the mode is not supported.
        FileNotFoundError: If the file does not exist.

    Note:
        This method is async and should be awaited.
    """
    print(json.dumps(parse_docstring(doc, source=None), indent=2))


def convert_pydantic_links(text: str) -> str:
    """
    Convert pydantic documentation links to absolute URLs.

    Handles two formats:
    1. Relative path links: ../concepts/models.md#model-copy
    2. Reference-style links: [`text`][pydantic.BaseModel.something]
    """
    import re
    import sys

    def replace_inline_link(match):
        link_text = match.group(1)
        link_path = match.group(2)

        # Check if it's a relative pydantic docs link
        if link_path.startswith('../concepts/') or link_path.startswith('./concepts/'):
            # Convert ../concepts/models.md#model-copy to concepts/models/#model-copy
            path = link_path.lstrip('./')
            # Remove .md extension and adjust anchor
            path = re.sub(r'\.md(#|$)', r'/\1', path)
            return f'[{link_text}](https://docs.pydantic.dev/latest/{path})'

        return match.group(0)

    def replace_reference_link(match):
        link_text = match.group(1)
        reference = match.group(2)

        # Map pydantic references to their API doc pages
        if reference.startswith('pydantic_core.'):
            url = f'https://docs.pydantic.dev/latest/api/pydantic_core/#{reference}'
            return f'[{link_text}]({url})'
        elif reference.startswith('pydantic.main.BaseModel.') or reference.startswith('pydantic.BaseModel.'):
            url = f'https://docs.pydantic.dev/latest/api/base_model/#{reference}'
            return f'[{link_text}]({url})'
        elif reference.startswith('pydantic.config.ConfigDict.') or reference.startswith('pydantic.ConfigDict'):
            url = f'https://docs.pydantic.dev/latest/api/config/#{reference}'
            return f'[{link_text}]({url})'
        elif reference.startswith('pydantic.fields.'):
            url = f'https://docs.pydantic.dev/latest/api/fields/#{reference}'
            return f'[{link_text}]({url})'
        elif reference.startswith('pydantic.functional_serializers.'):
            url = f'https://docs.pydantic.dev/latest/api/functional_serializers/#{reference}'
            return f'[{link_text}]({url})'
        elif reference.startswith('pydantic.root_model.'):
            url = f'https://docs.pydantic.dev/latest/api/root_model/#{reference}'
            return f'[{link_text}]({url})'
        elif reference.startswith('pydantic.types.'):
            url = f'https://docs.pydantic.dev/latest/api/types/#{reference}'
            return f'[{link_text}]({url})'
        elif reference.startswith('pydantic.'):
            # Generic pydantic reference - try base_model as default
            url = f'https://docs.pydantic.dev/latest/api/base_model/#{reference}'
            return f'[{link_text}]({url})'

        # Map Python stdlib references to docs.python.org
        elif reference.startswith('object.'):
            url = f'https://docs.python.org/3/library/stdtypes.html#{reference}'
            return f'[{link_text}]({url})'
        elif reference.startswith('functools.'):
            url = f'https://docs.python.org/3/library/functools.html#{reference}'
            return f'[{link_text}]({url})'
        elif reference.startswith('inspect.'):
            url = f'https://docs.python.org/3/library/inspect.html#{reference}'
            return f'[{link_text}]({url})'
        elif reference == 'frame-objects':
            url = 'https://docs.python.org/3/reference/datamodel.html#frame-objects'
            return f'[{link_text}]({url})'

        # Log unhandled reference-style links
        print(f"WARNING: Unhandled reference-style link: [{link_text}][{reference}]", file=sys.stderr)
        return match.group(0)

    # Match inline markdown links: [text](url)
    text = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', replace_inline_link, text)

    # Match reference-style markdown links: [text][reference]
    text = re.sub(r'\[([^\]]+)\]\[([^\]]+)\]', replace_reference_link, text)

    return text


def format_three_exclamation_notes(docstring: str) -> str:
    """
    Convert MkDocs admonitions into the alert syntax the docs theme renders.

    Receives a docstring that contains lines like:

        !!! warning "Deprecated"
        This method is now deprecated; use `model_copy` instead.

    And converts them to:

        > [!WARNING] Deprecated
        > This method is now deprecated; use `model_copy` instead.

    Two body layouts occur in the wild. Pydantic writes the body flush against
    the marker (as above); mkdocstrings indents it by four spaces, which is also
    how it carries fenced code blocks. Indented bodies are dedented rather than
    stripped, so their fences survive as real Markdown instead of collapsing
    into blockquote prose.

    Types whose body is normally a code block (``example``, ``quote``) become a
    bold lead-in instead of an alert, because a blockquote would swallow the
    fence. Unknown types keep their body and lose only the marker -- emitting
    ``!!! whatever`` verbatim just puts unrenderable syntax on the page.

    Also converts relative pydantic documentation links to absolute URLs.
    """
    # First convert any pydantic-relative links to absolute URLs
    docstring = convert_pydantic_links(docstring)

    lines = docstring.split("\n")
    result = []
    i = 0

    while i < len(lines):
        match = _ADMONITION_RE.match(lines[i])
        if not match:
            result.append(lines[i])
            i += 1
            continue

        kind = match.group("kind").lower()
        title = (match.group("title") or "").strip()
        if len(title) >= 2 and title[0] == '"' and title[-1] == '"':
            title = title[1:-1].strip()
        i += 1

        body, i = _collect_admonition_body(lines, i)

        if kind in _ADMONITION_LEADINS:
            lead = _ADMONITION_LEADINS[kind]
            result.append(f"**{lead} — {title}**" if title else f"**{lead}**")
            result.append("")
            result.extend(body)
        elif kind in _ADMONITION_ALERTS:
            heading, lead_in = _admonition_heading(kind, title)
            if lead_in:
                body = [lead_in, ""] + body if body else [lead_in]
            result.append(f"> [!{_ADMONITION_ALERTS[kind]}] {heading}".rstrip())
            result.extend(f"> {line}" if line.strip() else ">" for line in body)
        else:
            # Unknown admonition type: keep the content, drop the marker.
            if title:
                result.append(f"**{title}**")
                result.append("")
            result.extend(body)

        result.append("")

    return "\n".join(result)


def _collect_admonition_body(lines: list, i: int) -> tuple:
    """
    Return (body_lines, next_index) for the admonition starting at line ``i``.

    An indented block (mkdocstrings) is consumed whole and dedented by four, so
    blank lines and fenced code inside it are preserved. An unindented body
    (pydantic) runs to the first blank line, matching the original behaviour.
    """
    while i < len(lines) and not lines[i].strip():
        i += 1

    if i >= len(lines):
        return [], i

    if lines[i].startswith("    "):
        body, pending_blanks = [], []
        while i < len(lines):
            line = lines[i]
            if not line.strip():
                pending_blanks.append("")
                i += 1
            elif line.startswith("    "):
                body.extend(pending_blanks)
                pending_blanks = []
                body.append(line[4:])
                i += 1
            else:
                break
        return body, i

    body = []
    while i < len(lines) and lines[i].strip():
        body.append(lines[i].strip())
        i += 1
    return body, i


def _admonition_heading(kind: str, title: str) -> tuple:
    """
    Return (heading, lead_in) for an alert-style admonition.

    mkdocstrings packs the whole message into the title for ``deprecated``
    (e.g. ``"1.4.2 Use asdict instead."``), which is too long for a heading, so
    it moves into the body instead.
    """
    if kind == "deprecated":
        return "Deprecated", title
    if kind in ("version-added", "version-changed"):
        default = "Added in a later version" if kind == "version-added" else "Changed"
        return title or default, ""
    # Pydantic points at its own site for methods inherited from BaseModel.
    if title == "Usage Documentation":
        return "Usage Documentation (external docs for inherited method)", ""
    return title, ""


def test_convert_rst_roles():
    assert convert_rst_roles(":func:`tool` does a thing") == "`tool` does a thing"
    # A leading ~ means "display the last component only".
    assert convert_rst_roles(":class:`~pkg.mod.Name`") == "`Name`"
    assert convert_rst_roles(":class:`pkg.mod.Name`") == "`pkg.mod.Name`"
    # An explicit title wins over the target.
    assert convert_rst_roles(":meth:`the resolver <pkg.Thing.run>`") == "`the resolver`"
    assert convert_rst_roles(":mod:`pkg.testing` — helpers") == "`pkg.testing` — helpers"
    # Two roles on one line.
    assert convert_rst_roles(":func:`a` / :func:`b`") == "`a` / `b`"
    # Code fences are left alone.
    fenced = "```python\nx = ':class:`Foo`'\n```"
    assert convert_rst_roles(fenced) == fenced
    print("test_convert_rst_roles: ok")


def test_dedent_nested_sections():
    # A sync wrapper prepends its own summary to the wrapped __doc__, leaving
    # the borrowed body indented and its sections invisible to the parser.
    doc = (
        "Synchronous variant of run_agent.\n"
        "\n"
        "Run the agent and return the final text.\n"
        "\n"
        "    Call this from inside a task.\n"
        "\n"
        "    Args:\n"
        "        prompt: The user prompt.\n"
        "\n"
        "    Returns:\n"
        "        The final answer.\n"
    )
    fixed = dedent_nested_sections(doc)
    assert "\nArgs:\n" in fixed
    assert "\n    prompt: The user prompt.\n" in fixed
    assert "\nCall this from inside a task.\n" in fixed

    # A well-formed docstring is untouched.
    ok = "Do a thing.\n\nArgs:\n    x: A value.\n"
    assert dedent_nested_sections(ok) == ok

    # No sections at all: untouched.
    plain = "Just a sentence.\n\n    indented example\n"
    assert dedent_nested_sections(plain) == plain
    print("test_dedent_nested_sections: ok")


def test_format_three_exclamation_notes():
    # Pydantic style: body flush against the marker, ends at the blank line.
    out = format_three_exclamation_notes(
        '!!! warning "Deprecated"\nUse `model_copy` instead.\n\nOther text.'
    )
    assert "> [!WARNING] Deprecated" in out
    assert "> Use `model_copy` instead." in out
    assert "\nOther text." in out

    # A multi-word title survives (the old split(" ")[2] kept only "Deprecated").
    out = format_three_exclamation_notes('!!! warning "Deprecated since 1.0"\nGone soon.')
    assert "> [!WARNING] Deprecated since 1.0" in out

    # A bare marker keeps its body (the old code dropped the line entirely).
    out = format_three_exclamation_notes("!!! warning\nSomething to watch out for.")
    assert "> [!WARNING]" in out
    assert "> Something to watch out for." in out

    # mkdocstrings style: an indented code block must come out as real Markdown.
    out = format_three_exclamation_notes(
        '!!! example "`str` input"\n\n    ```python\n    f("b")\n    ```\n'
    )
    assert "**Example — `str` input**" in out
    assert "\n```python\n" in out
    assert '\nf("b")\n' in out
    assert "!!!" not in out

    # deprecated packs the message into the title; it belongs in the body.
    out = format_three_exclamation_notes('!!! deprecated "1.4.2 Use `asdict` instead."')
    assert "> [!WARNING] Deprecated" in out
    assert "> 1.4.2 Use `asdict` instead." in out

    out = format_three_exclamation_notes('!!! version-added "Added in `x` 0.3.0"')
    assert "> [!NOTE] Added in `x` 0.3.0" in out

    # Unknown types lose the marker but keep the content.
    out = format_three_exclamation_notes('!!! newthing "A Title"\n\n    body text\n')
    assert "!!!" not in out
    assert "**A Title**" in out
    assert "body text" in out
    print("test_format_three_exclamation_notes: ok")


def main():
    test_parse_params()
    test_parse_args()
    test_parse_google_sections()
    test_convert_rst_roles()
    test_dedent_nested_sections()
    test_format_three_exclamation_notes()


if __name__ == "__main__":
    main()
