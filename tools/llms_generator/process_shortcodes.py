#!/usr/bin/env python3
"""
Hugo Shortcode Processor for Markdown Output

This script post-processes Hugo-generated markdown files to convert shortcodes
into clean markdown equivalents.

Usage:
    python process_shortcodes.py --variant=union --version=v2 --input-dir=dist/docs/v2/union/tmp-md --output-dir=dist/docs/v2/union
"""

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Dict, Any, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from page_paths import (  # noqa: E402  (path shim must precede the import)
    PAGE_SUFFIX,
    iter_page_twins,
    iter_pages,
    page_for,
    root_page,
    source_dir_of,
    url_dir_of,
)

# Handle TOML parsing with fallbacks
try:
    import tomllib  # Python 3.11+
    def load_toml(file_handle):
        return tomllib.load(file_handle)
except ImportError:
    try:
        import tomli as tomllib
        def load_toml(file_handle):
            return tomllib.load(file_handle)
    except ImportError:
        try:
            import toml as tomllib
            def load_toml(file_handle):
                return tomllib.load(file_handle)
        except ImportError:
            print("Error: No TOML library available. Please install tomli or toml.")
            def load_toml(file_handle):
                return {}


# {{< code ... >}}: the attribute string is group 1.
CODE_SHORTCODE = re.compile(r'\{\{<\s*code\s+([^>]*?)\s*/?>\}\}')
# One named shortcode attribute: name=value, the value double-quoted, single-quoted or bare.
_SHORTCODE_ATTR = re.compile(r'(\w+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|(\S+))')
# What code.html strips before comparing a line with a fragment marker.
_MARKER_PREFIX = re.compile(r'^\s*(#|//|/\*+|\*+)?\s*')


def parse_shortcode_attrs(attr_string: str) -> Dict[str, str]:
    """Named shortcode attributes, in any order, quoted or not (Hugo's `.Get`)."""
    attrs = {}
    for m in _SHORTCODE_ATTR.finditer(attr_string):
        name, dq, sq, bare = m.groups()
        attrs[name] = dq if dq is not None else sq if sq is not None else bare
    return attrs


def render_code_include(
    file_content: str,
    fragment: Optional[str] = None,
    line_from: Optional[str] = None,
    line_to: Optional[str] = None,
    show_fragments: bool = False,
) -> str:
    """The code a {{< code >}} shortcode shows, selected as layouts/shortcodes/code.html does.

    1. `fragment`: the lines between its start and end markers (a marker matches once a
       leading comment prefix is stripped). Otherwise `from` and `to` (1-based, inclusive),
       when both are set. Otherwise the whole file.
    2. Every line containing `docs-fragment` is dropped (any fragment's marker, not only the
       selected one's), unless `show_fragments` is set.
    3. Leading blank lines go, runs of blank lines collapse to one, and a trailing blank
       line goes.

    A fragment that isn't found yields no lines; Hugo has already failed the build for it.
    """
    lines = file_content.split('\n')

    if fragment:
        start_marker = f"{{{{docs-fragment {fragment}}}}}"
        end_marker = f"{{{{/docs-fragment {fragment}}}}}"
        selected, in_fragment = [], False
        for line in lines:
            clean = _MARKER_PREFIX.sub('', line, count=1)
            if clean == start_marker:
                in_fragment = True
            elif clean == end_marker:
                break
            elif in_fragment:
                selected.append(line)
    elif line_from and line_to:
        start, end = int(line_from), int(line_to)
        selected = lines[start - 1:end]
    else:
        selected = lines

    if not show_fragments:
        selected = [line for line in selected if 'docs-fragment' not in line]

    normalized, prev_blank = [], True
    for line in selected:
        blank = line.strip(' \t\r') == ''
        if blank and prev_blank:
            continue
        normalized.append(line)
        prev_blank = blank
    if normalized and normalized[-1].strip(' \t\r') == '':
        normalized.pop()

    return '\n'.join(normalized)


class ShortcodeProcessor:
    def __init__(self, variant: str, version: str = "v2", base_path: str = "", input_dir: str = ""):
        self.variant = variant
        self.version = version
        self.base_path = Path(base_path) if base_path else Path.cwd()
        self.input_dir = Path(input_dir) if input_dir else Path.cwd()
        self.key_mappings = self._load_key_mappings()

    def _load_key_mappings(self) -> Dict[str, Dict[str, str]]:
        """Load key mappings from unionai-docs-infra/hugo.site.toml dynamically."""
        try:
            toml_path = self.base_path / "unionai-docs-infra" / "hugo.site.toml"
            if not toml_path.exists():
                print(f"Warning: hugo.site.toml not found at {toml_path}")
                return {}

            # Try binary mode first (for tomllib), then text mode (for toml/tomli)
            try:
                with open(toml_path, 'rb') as f:
                    config = load_toml(f)
            except (TypeError, UnicodeDecodeError):
                with open(toml_path, 'r', encoding='utf-8') as f:
                    config = load_toml(f)

            # Extract key mappings from params.key
            key_params = config.get('params', {}).get('key', {})

            # Transform the nested structure to a flat mapping per variant
            mappings = {}
            variants = ['flyte', 'union']

            for variant in variants:
                mappings[variant] = {}
                for key_type, variant_values in key_params.items():
                    if isinstance(variant_values, dict) and variant in variant_values:
                        mappings[variant][key_type] = variant_values[variant]

            return mappings

        except Exception as e:
            print(f"Error loading key mappings from hugo.site.toml: {e}")
            return {}





    def process_file(self, file_path: Path) -> str:
        """Process a single markdown file and return the processed content."""
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()

        # Process shortcodes recursively to handle nesting
        processed_content = self.process_shortcodes_recursive(content)

        # Normalize vertical spacing
        processed_content = self.normalize_vertical_spacing(processed_content)

        return processed_content

    def normalize_vertical_spacing(self, content: str) -> str:
        """Normalize vertical spacing to maximum one empty line between blocks and remove leading empty lines."""
        # Split content into lines
        lines = content.split('\n')
        normalized_lines = []

        # Track consecutive empty lines and whether we've found content yet
        empty_line_count = 0
        found_content = False

        for line in lines:
            if line.strip() == '':
                empty_line_count += 1
                # Only add empty line if we've found content and haven't exceeded our limit
                if found_content and empty_line_count <= 1:
                    normalized_lines.append(line)
            else:
                # Reset counter when we hit a non-empty line
                empty_line_count = 0
                found_content = True
                normalized_lines.append(line)

        # Join lines back together and ensure we don't end with multiple empty lines
        result = '\n'.join(normalized_lines)

        # Remove trailing whitespace and ensure single trailing newline
        result = result.rstrip() + '\n'

        return result

    def process_shortcodes_recursive(self, content: str, max_depth: int = 10) -> str:
        """Recursively process shortcodes to handle arbitrary nesting depth."""
        if max_depth <= 0:
            return content  # Prevent infinite recursion

        original_content = content

        # Process container shortcodes first (they may contain other shortcodes)
        content = self.process_variant_shortcodes_recursive(content)
        content = self.process_markdown_shortcodes_recursive(content)
        content = self.process_grid_shortcodes_recursive(content)
        content = self.process_dropdown_shortcodes_recursive(content)
        content = self.process_tabs_shortcodes_recursive(content)

        # Then process leaf shortcodes
        content = self.process_code_shortcodes(content)
        content = self.process_note_shortcodes_recursive(content)
        content = self.process_llm_bundle_note_shortcodes(content)
        content = self.process_warning_shortcodes_recursive(content)
        content = self.process_link_card_shortcodes_recursive(content)
        content = self.process_multiline_shortcodes(content)
        content = self.process_icon_shortcodes(content)
        content = self.process_button_link_shortcodes_recursive(content)
        content = self.process_key_shortcodes(content)
        content = self.process_docs_home_shortcodes(content)
        content = self.process_download_shortcodes(content)
        content = self.process_youtube_shortcodes(content)

        # If content changed, recurse to handle any newly exposed shortcodes
        if content != original_content:
            content = self.process_shortcodes_recursive(content, max_depth - 1)

        return content

    def process_code_shortcodes(self, content: str) -> str:
        """Process {{< code file="..." ... >}} shortcodes into fenced code blocks.

        Attributes are read by name, in any order, quoted or not, as Hugo's `.Get` reads
        them, and the code is selected exactly as layouts/shortcodes/code.html selects it
        (see render_code_include). The twin must show what the page shows: matching only
        `lang="..." fragment="..."` in that order inlined the whole file for every other
        form, which was half of all embeds (DOCP-95).
        """

        def replace_code(match):
            attrs = parse_shortcode_attrs(match.group(1))
            file_path = attrs.get('file')
            if not file_path:
                return match.group(0)

            try:
                full_path = self.resolve_file_path(file_path)
                with open(full_path, 'r', encoding='utf-8') as f:
                    file_content = f.read()
            except Exception as e:
                return f"```\n# Error reading file: {file_path}\n# {str(e)}\n```"

            code = render_code_include(
                file_content,
                fragment=attrs.get('fragment'),
                line_from=attrs.get('from'),
                line_to=attrs.get('to'),
                show_fragments=bool(attrs.get('show_fragments')),
            )
            lang_str = attrs.get('lang') or ""
            source_url = file_path
            if source_url.startswith('/unionai-examples/'):
                source_url = 'https://github.com/unionai/unionai-examples/blob/main/' + source_url[len('/unionai-examples/'):]
            # Code that itself contains a ``` fence (markdown in a string) would close a
            # three-backtick fence early: fence it with one more backtick than its longest run.
            fence = '`' * max(3, max((len(r) for r in re.findall(r'`+', code)), default=0) + 1)
            return f"{fence}{lang_str}\n{code}\n{fence}\n\n*Source: {source_url}*"

        return CODE_SHORTCODE.sub(replace_code, content)

    def process_note_shortcodes_recursive(self, content: str) -> str:
        """Process {{< note >}} shortcodes with support for nested shortcodes."""
        return self.process_note_shortcodes(content)  # Delegate to main function

    def process_note_shortcodes(self, content: str) -> str:
        """Process {{< note >}} shortcodes."""
        pattern = r'\{\{<\s*note(?:\s+title="([^"]*)")?[^>]*>\}\}(.*?)\{\{<\s*/note\s*>\}\}'

        def replace_note(match):
            title, note_content = match.groups()
            title = title or "Note"

            # Convert to markdown blockquote
            lines = note_content.strip().split('\n')
            quoted_lines = [f"> {line}" if line.strip() else ">" for line in lines]

            return f"> **📝 {title}**\n>\n" + "\n".join(quoted_lines)

        return re.sub(pattern, replace_note, content, flags=re.DOTALL)

    def process_llm_bundle_note_shortcodes(self, content: str) -> str:
        """Strip {{< llm-bundle-note >}}. RETIRED (DOC-1358) — emits nothing.

        Kept for the same reason as the Hugo template: already-cut tags still call it,
        and every served version is processed by the branch tip's tooling. Without this
        the raw shortcode would leak into the twin for those cuts.
        """
        return re.sub(r'\{\{<\s*llm-bundle-note\s*>\}\}\n?', '', content)

    def process_warning_shortcodes_recursive(self, content: str) -> str:
        """Process {{< warning >}} shortcodes with support for nested shortcodes."""
        return self.process_warning_shortcodes(content)  # Delegate to main function

    def process_warning_shortcodes(self, content: str) -> str:
        """Process {{< warning >}} shortcodes."""
        pattern = r'\{\{<\s*warning(?:\s+title="([^"]*)")?[^>]*>\}\}(.*?)\{\{<\s*/warning\s*>\}\}'

        def replace_warning(match):
            title, warning_content = match.groups()
            title = title or "Warning"

            # Convert to markdown blockquote
            lines = warning_content.strip().split('\n')
            quoted_lines = [f"> {line}" if line.strip() else ">" for line in lines]

            return f"> **⚠️ {title}**\n>\n" + "\n".join(quoted_lines)

        return re.sub(pattern, replace_warning, content, flags=re.DOTALL)

    def process_tabs_shortcodes_recursive(self, content: str) -> str:
        """Process {{< tabs >}} shortcodes with support for nested shortcodes."""
        return self.process_tabs_shortcodes(content)  # Delegate to main function

    def process_tabs_shortcodes(self, content: str) -> str:
        """Process {{< tabs >}} and {{< tab >}} shortcodes."""
        # First extract all tab content
        tab_pattern = r'\{\{<\s*tab\s+"([^"]*)"\s*>\}\}(.*?)\{\{<\s*/tab\s*>\}\}'
        tabs_pattern = r'\{\{<\s*tabs[^>]*>\}\}(.*?)\{\{<\s*/tabs\s*>\}\}'

        def replace_tabs(match):
            tabs_content = match.group(1)

            # Find all tabs within this tabs block
            tab_matches = re.findall(tab_pattern, tabs_content, flags=re.DOTALL)

            if not tab_matches:
                return "<!-- Empty tabs block -->"

            # Convert to markdown with headers
            result = []
            for i, (tab_title, tab_content) in enumerate(tab_matches):
                if i == 0:
                    result.append(f"### {tab_title}")
                else:
                    result.append(f"\n### {tab_title}")
                result.append(f"\n{tab_content.strip()}\n")

            return "\n".join(result)

        return re.sub(tabs_pattern, replace_tabs, content, flags=re.DOTALL)

    def process_icon_shortcodes(self, content: str) -> str:
        """Process {{< icon >}} shortcodes."""
        pattern = r'\{\{<\s*icon\s+"([^"]*)"\s*>\}\}'

        # Icon mapping to unicode equivalents
        icon_map = {
            "info-circle": "ℹ️",
            "exclamation-triangle": "⚠️",
            "check": "✅",
            "times": "❌",
            "arrow-right": "→",
            "arrow-left": "←",
            "download": "📥",
            "upload": "📤",
            "home": "🏠",
            "settings": "⚙️",
            "search": "🔍",
        }

        def replace_icon(match):
            icon_name = match.group(1)
            return icon_map.get(icon_name, f"[{icon_name}]")

        return re.sub(pattern, replace_icon, content)

    def process_button_link_shortcodes_recursive(self, content: str) -> str:
        """Process {{< button-link >}} shortcodes with support for nested shortcodes."""
        return self.process_button_link_shortcodes(content)  # Delegate to main function

    def process_button_link_shortcodes(self, content: str) -> str:
        """Process {{< button-link >}} shortcodes."""
        pattern = r'\{\{<\s*button-link\s+href="([^"]*)"\s*>\}\}(.*?)\{\{<\s*/button-link\s*>\}\}'

        def replace_button_link(match):
            href, link_text = match.groups()
            return f"[{link_text.strip()}]({href})"

        return re.sub(pattern, replace_button_link, content, flags=re.DOTALL)

    def process_variant_shortcodes(self, content: str) -> str:
        """Process {{< variant >}} and {{% variant %}} shortcodes for conditional content.

        The `{{% %}}` form gates a single list item inline, with the opening tag at the
        end of the previous item's line. Its content is kept verbatim, leading newline
        included, so the item stays in the surrounding list.
        """
        pattern = (
            r'\{\{(?P<delim>[<%])\s*variant\s+(?P<spec>[^>%]*)[>%]\}\}'
            r'(?P<body>.*?)\{\{(?P=delim)\s*/variant\s*[>%]\}\}'
        )

        def replace_variant(match):
            variant_spec, variant_content = match.group('spec'), match.group('body')

            # Parse variant specification (e.g., "union" or "!flyte")
            # Handle space-separated variants and negation
            variants = [v.strip() for v in variant_spec.split()]

            include_variants = [v for v in variants if not v.startswith('!')]
            exclude_variants = [v[1:] for v in variants if v.startswith('!')]

            # Check if current variant should include this content
            should_include = True

            # If there are include variants specified, current variant must be in the list
            if include_variants:
                should_include = self.variant in include_variants

            # If there are exclude variants specified, current variant must NOT be in the list
            if exclude_variants:
                should_include = should_include and (self.variant not in exclude_variants)

            if not should_include:
                return ""
            # Only a block's surrounding newlines are layout. Inline, the spaces are the text's own.
            if match.group('delim') == '%' or '\n' not in variant_content:
                return variant_content
            return variant_content.strip()

        return re.sub(pattern, replace_variant, content, flags=re.DOTALL)

    def process_variant_shortcodes_recursive(self, content: str) -> str:
        """Process {{< variant >}} shortcodes with support for nested shortcodes."""
        return self.process_variant_shortcodes(content)  # Delegate to main function

    def process_markdown_shortcodes(self, content: str) -> str:
        """Process {{< markdown >}} shortcodes by removing them (they serve no purpose in markdown output)."""
        # Remove markdown shortcode containers, keeping only the content
        pattern = r'\{\{<\s*markdown[^>]*>\}\}(.*?)\{\{<\s*/markdown\s*>\}\}'

        def replace_markdown(match):
            return match.group(1)

        return re.sub(pattern, replace_markdown, content, flags=re.DOTALL)

    def process_markdown_shortcodes_recursive(self, content: str) -> str:
        """Process {{< markdown >}} shortcodes with support for nested shortcodes."""
        return self.process_markdown_shortcodes(content)  # Delegate to main function

    def process_grid_shortcodes_recursive(self, content: str) -> str:
        """Process {{< grid >}} shortcodes with support for nested shortcodes."""
        return self.process_grid_shortcodes(content)  # Delegate to main function

    def process_grid_shortcodes(self, content: str) -> str:
        """Process {{< grid >}} shortcodes by converting them to markdown structure."""
        pattern = r'\{\{<\s*grid[^>]*>\}\}(.*?)\{\{<\s*/grid\s*>\}\}'

        def replace_grid(match):
            grid_content = match.group(1).strip()
            # Just return the content without the grid wrapper
            # The nested shortcodes (like link-card) will be processed separately
            return grid_content

        return re.sub(pattern, replace_grid, content, flags=re.DOTALL)

    def resolve_file_path(self, file_path: str) -> Path:
        """Resolve shortcode file paths to actual file system paths."""
        # Handle different prefixes
        if file_path.startswith('/unionai-examples/'):
            # Example files are in the unionai-examples/ subdirectory
            return self.base_path / file_path.lstrip('/')
        elif file_path.startswith('/static/'):
            return self.base_path / 'static' / file_path[8:]
        elif file_path.startswith('/_static/'):
            return self.base_path / 'content' / '_static' / file_path[9:]
        else:
            return self.base_path / file_path.lstrip('/')

    def process_grid_shortcodes_recursive(self, content: str) -> str:
        """Process {{< grid >}} shortcodes with support for nested shortcodes."""
        return self.process_grid_shortcodes(content)  # Delegate to main function

    def process_grid_shortcodes(self, content: str) -> str:
        """Process {{< grid >}} shortcodes by converting them to markdown structure."""
        pattern = r'\{\{<\s*grid[^>]*>\}\}(.*?)\{\{<\s*/grid\s*>\}\}'

        def replace_grid(match):
            grid_content = match.group(1).strip()
            # Just return the content without the grid wrapper
            # The nested shortcodes (like link-card) will be processed separately
            return grid_content

        return re.sub(pattern, replace_grid, content, flags=re.DOTALL)

    def process_dropdown_shortcodes_recursive(self, content: str) -> str:
        """Process {{< dropdown >}} shortcodes with support for nested shortcodes."""
        return self.process_dropdown_shortcodes(content)  # Delegate to main function

    def process_dropdown_shortcodes(self, content: str) -> str:
        """Process {{< dropdown >}} shortcodes by converting them to markdown collapsible sections."""
        pattern = r'\{\{<\s*dropdown\s+title="([^"]*?)"[^>]*>\}\}(.*?)\{\{<\s*/dropdown\s*>\}\}'

        def replace_dropdown(match):
            title, dropdown_content = match.groups()
            # Convert to markdown collapsible section
            return f"\n<details>\n<summary>{title}</summary>\n\n{dropdown_content.strip()}\n\n</details>\n"

        return re.sub(pattern, replace_dropdown, content, flags=re.DOTALL)

    def process_link_card_shortcodes_recursive(self, content: str) -> str:
        """Process {{< link-card >}} shortcodes with support for nested shortcodes."""
        return self.process_link_card_shortcodes(content)  # Delegate to main function

    def process_link_card_shortcodes(self, content: str) -> str:
        """Process {{< link-card >}} shortcodes by converting them to markdown links."""
        pattern = r'\{\{<\s*link-card\s+target="([^"]*)"\s*(?:icon="([^"]*)")?\s*(?:title="([^"]*)")?\s*[^>]*>\}\}(.*?)\{\{<\s*/link-card\s*>\}\}'

        def replace_link_card(match):
            target, icon, title, card_content = match.groups()

            # Create markdown card representation
            title = title or "Link"
            # Use target URL as-is
            return f"\n### [{title}]({target})\n\n{card_content.strip()}\n"

        return re.sub(pattern, replace_link_card, content, flags=re.DOTALL)

    def process_multiline_shortcodes(self, content: str) -> str:
        """Process {{< multiline >}} shortcodes by preserving the content without formatting."""
        pattern = r'\{\{<\s*multiline[^>]*>\}\}(.*?)\{\{<\s*/multiline\s*>\}\}'

        def replace_multiline(match):
            multiline_content = match.group(1).strip()
            # For multiline content (often CLI options), just return the content
            # This preserves line breaks and formatting
            return multiline_content

        return re.sub(pattern, replace_multiline, content, flags=re.DOTALL)

    def process_key_shortcodes(self, content: str) -> str:
        """Process key shortcodes by replacing them with variant-specific values.

        Both Hugo delimiter forms are handled: `{{< key x >}}` and `{{% key x %}}`.
        Headings use the percent form on purpose (DOC-1357) -- Hugo resolves it
        before goldmark computes the heading id, which is what keeps the anchor
        stable across builds. Missing that form here would leave raw shortcode
        text in the generated markdown twin / llms-full.txt output.
        """
        pattern = r'\{\{(?:<\s*key\s+([^>]*?)\s*>|%\s*key\s+([^%]*?)\s*%)\}\}'

        def replace_key(match):
            key_name = (match.group(1) or match.group(2)).strip()

            # Get the mapping for the current variant from dynamically loaded config
            variant_mappings = self.key_mappings.get(self.variant, {})

            # Return the mapped value or the key name if not found
            return variant_mappings.get(key_name, f"{{{{< key {key_name} >}}}}")

        return re.sub(pattern, replace_key, content)

    def process_docs_home_shortcodes(self, content: str) -> str:
        """Process {{< docs_home >}} shortcodes by creating variant-specific links."""
        pattern = r'\{\{<\s*docs_home\s+([^>]*)\s*>\}\}'

        def replace_docs_home(match):
            # Must match layouts/shortcodes/docs_home.html exactly: absolute host, and NO
            # trailing slash. Content writes `{{< docs_home union v2 >}}/some/path`, so a
            # trailing slash here yields `//some/path` in every twin that uses it.
            args = match.group(1).strip().split()
            base = "https://www.union.ai/docs"
            if len(args) >= 2:
                variant, version = args[0], args[1]
            elif len(args) >= 1:
                variant, version = args[0], self.version
            else:
                return base
            if variant == "root":
                return f"{base}/{version}"
            return f"{base}/{version}/{variant}"

        return re.sub(pattern, replace_docs_home, content)

    def process_download_shortcodes(self, content: str) -> str:
        """Process {{< download >}} shortcodes by creating markdown download links."""
        # Match both positional and named parameter formats
        pattern = r'\{\{<\s*download\s+([^>]*)\s*>\}\}'

        def replace_download(match):
            params = match.group(1).strip()

            # Parse parameters
            url = None
            name = None
            description = None
            display = None

            # Handle named parameters
            if 'file=' in params:
                url_match = re.search(r'file="([^"]*)"|file=\'([^\']*)\'|file=([^\s]+)', params)
                if url_match:
                    url = url_match.group(1) or url_match.group(2) or url_match.group(3)

            # Handle positional parameters
            if not url:
                parts = re.findall(r'"([^"]*)"|\s*([^\s"]+)', params)
                flat_parts = [p[0] if p[0] else p[1] for p in parts if p[0] or p[1]]
                if len(flat_parts) > 0:
                    url = flat_parts[0]
                if len(flat_parts) > 1:
                    name = flat_parts[1]
                if len(flat_parts) > 2:
                    description = flat_parts[2]

            # Check for display parameter
            display_match = re.search(r'display="([^"]*)"|display=\'([^\']*)\'|display=([^\s]+)', params)
            if display_match:
                display = display_match.group(1) or display_match.group(2) or display_match.group(3)

            if not url:
                return match.group(0)  # Return original if no URL found

            # Default name to filename if not provided
            if not name:
                name = url.split('/')[-1] if '/' in url else url

            # Create markdown link
            # Use URL as-is
            download_link = f"📥 [{name}]({url})"

            # Add description if provided
            if description:
                if display == "paragraph":
                    return f"\n**{download_link}**\n\n*{description}*\n"
                else:
                    return f"{download_link} - {description}"
            else:
                if display == "paragraph":
                    return f"\n**{download_link}**\n"
                else:
                    return download_link

        return re.sub(pattern, replace_download, content)

    def process_youtube_shortcodes(self, content: str) -> str:
        """Process {{< youtube >}} shortcodes by creating markdown YouTube links."""
        pattern = r'\{\{<\s*youtube\s+([^>]*)\s*>\}\}'

        def replace_youtube(match):
            video_id = match.group(1).strip()
            # Remove quotes if present
            video_id = video_id.strip('"\'')

            # Create markdown link to YouTube video
            youtube_url = f"https://www.youtube.com/watch?v={video_id}"
            return f"📺 [Watch on YouTube]({youtube_url})"

        return re.sub(pattern, replace_youtube, content)

    def process_internal_links(self, content: str, current_file_path: Path) -> str:
        """Convert Hugo-style internal links to proper .md file references."""
        # Pattern to match markdown links that are not external (don't start with http/https/mailto/etc)
        link_pattern = r'\[([^\]]*)\]\(([^)]+)\)'

        def replace_link(match):
            link_text, link_url = match.groups()

            # Skip external links (http/https/mailto/ftp/etc)
            if re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:', link_url):
                return match.group(0)

            # Skip anchor-only links
            if link_url.startswith('#'):
                return match.group(0)

            # Split URL and anchor
            url_parts = link_url.split('#', 1)
            base_url = url_parts[0]
            anchor = '#' + url_parts[1] if len(url_parts) > 1 else ''

            if not base_url:  # Empty base URL means anchor-only
                return match.group(0)

            # Convert Hugo-style path to final .md file reference
            current_dir = current_file_path.parent
            try:
                if base_url.startswith('/'):
                    # Absolute path from site root - convert to relative
                    site_root = Path('dist/docs') / self.version / self.variant
                    target_path = site_root / base_url.lstrip('/')
                else:
                    # Relative path from current file
                    target_path = (current_dir / base_url).resolve()

                # Predict what the final structure will look like after processing
                # We need to determine if this will be a single page or section page

                # First, check if there's a directory - this means it will be a section with index.md
                if target_path.exists() and target_path.is_dir():
                    # Will be a directory with index.md
                    rel_path = os.path.relpath(target_path / 'index.md', current_dir)
                    return f'[{link_text}]({rel_path}{anchor})'

                # If target_path doesn't exist as directory, it might become a single .md file
                # Check if there would be a corresponding .md file
                parent_dir = target_path.parent
                target_name = target_path.name

                # Check if there will be a {name}.md file in the parent directory
                potential_md_file = parent_dir / f"{target_name}.md"
                potential_index_dir = parent_dir / target_name

                # Priority: if there's a directory with that name, it becomes {dir}/index.md
                if potential_index_dir.exists() and potential_index_dir.is_dir():
                    rel_path = os.path.relpath(potential_index_dir / 'index.md', current_dir)
                    return f'[{link_text}]({rel_path}{anchor})'

                # Otherwise, assume it will become {name}.md
                rel_path = os.path.relpath(potential_md_file, current_dir)
                return f'[{link_text}]({rel_path}{anchor})'

            except Exception as e:
                print(f"Error processing link '{link_url}' in {current_file_path}: {e}")
                return match.group(0)

            except Exception as e:
                print(f"Error processing link '{link_url}' in {current_file_path}: {e}")
                return match.group(0)

        return re.sub(link_pattern, replace_link, content)


def main():
    parser = argparse.ArgumentParser(description='Process Hugo shortcodes in markdown files')
    parser.add_argument('--variant', required=True, help='Site variant (e.g., union, flyte)')
    parser.add_argument('--version', help='Documentation version (e.g., v1, v2)', default='v2')
    parser.add_argument('--input-dir', required=True, help='Input directory with markdown files')
    parser.add_argument('--output-dir', required=True, help='Output directory for processed files')
    parser.add_argument('--base-path', help='Base path for resolving file references', default='')
    parser.add_argument('--quiet', '-q', action='store_true', help='Suppress progress output')

    args = parser.parse_args()
    quiet = args.quiet

    input_dir = Path(args.input_dir)
    # Absolute: link resolution below compares resolved link targets against
    # this root, and `Path.relative_to()` between a resolved absolute path and
    # a relative root raises -- which the link fixer would swallow, silently
    # leaving every link unrewritten.
    output_dir = Path(args.output_dir).resolve()

    if not input_dir.exists():
        print(f"Error: Input directory {input_dir} does not exist")
        return 1

    content_root = (Path(args.base_path or '.') / 'content').resolve()

    # Clean up any page files this stage owns, so a rebuild over an existing
    # tree cannot leave a stale twin behind (cannot rmtree -- output_dir is the
    # HTML dist tree). Section bundles are written later by build_llm_docs.py
    # and are not twins, so they stay.
    if output_dir.exists():
        for llm_file in iter_page_twins(output_dir):
            llm_file.unlink()
        stale_root = root_page(output_dir)
        if stale_root.exists():
            stale_root.unlink()

    processor = ShortcodeProcessor(args.variant, args.version, args.base_path, args.input_dir)

    # Process all markdown files
    for md_file in input_dir.rglob('*.txt'):  # Hugo outputs .txt for MD format
        # Calculate relative path to preserve directory structure
        rel_path = md_file.relative_to(input_dir)

        # Skip files not useful in markdown documentation context
        if (str(rel_path) == '404/index.txt' or
            rel_path.name == '404.txt' or
            str(rel_path).startswith('__docs_builder__/')):
            continue

        # The twin for the page served at URL path `p` is the file `p + '.md'`,
        # so it sits BESIDE the page's directory rather than inside it
        # (`a/b/foo/index.html` -> `a/b/foo.md`). See page_paths.py.
        url_dir = '' if rel_path.parent == Path('.') else str(rel_path.parent)

        # The variant root deliberately has no twin (DOC-1432 A2): it would land
        # outside the variant tree, at /docs/<version>/<variant>.md, and
        # llms.txt is the root's agent surface. It is still rendered, because
        # build_llm_docs.py walks the whole tree from it -- it goes to the
        # ROOT_INTERMEDIATE hand-off file, which stage 2 deletes.
        output_file = page_for(output_dir, url_dir)

        # Create output directory if needed (should already exist from HTML build)
        output_file.parent.mkdir(parents=True, exist_ok=True)

        if not quiet:
            print(f"Processing: {rel_path} -> {output_file.relative_to(output_dir)}")

        try:
            processed_content = processor.process_file(md_file)

            # Skip variant-excluded pages (Hugo emits empty .txt for them)
            if not processed_content.strip():
                continue

            with open(output_file, 'w', encoding='utf-8') as f:
                f.write(processed_content)

        except Exception as e:
            print(f"Error processing {rel_path}: {e}")

    # Synthesize the variant root's page. Hugo emits no markdown for the home
    # page, and the root is where build_llm_docs.py starts its depth-first walk
    # of the whole tree, so without it there is no llms.txt, no llms-full.txt
    # and no root bundle.
    #
    # It is written to ROOT_INTERMEDIATE rather than to a twin: the variant root
    # deliberately has no twin (DOC-1432 A2) -- its twin would land outside the
    # variant tree at /docs/<version>/<variant>.md, and llms.txt is the root's
    # agent surface. build_llm_docs.py deletes this file once it has walked it.
    root_index = root_page(output_dir)
    if not root_index.exists():
        if not quiet:
            print(f"Creating root page intermediate ({root_index.name})...")

        # Top-level directories that have a page twin (doc sections only)
        top_level_dirs = []
        for item in output_dir.iterdir():
            if item.is_dir() and page_for(output_dir, item.name).exists():
                top_level_dirs.append(item.name)

        # Sort directories by priority (User Guide first, Release Notes last)
        def get_priority(dirname):
            priority_map = {
                'user-guide': 1,
                'tutorials': 2,
                'integrations': 3,
                'api-reference': 4,
                'community': 5,
                'release-notes': 6
            }
            return priority_map.get(dirname, 999)  # Unknown sections go to end

        top_level_dirs.sort(key=get_priority)

        # Create root index content
        root_content = f"""# Documentation

Welcome to the documentation.

## Subpages

"""

        for dir_name in top_level_dirs:
            # Convert directory names to proper titles
            title = dir_name.replace('-', ' ').title()
            if dir_name == 'user-guide':
                title = 'User Guide'
            elif dir_name == 'api-reference':
                title = 'API Reference'
            elif dir_name == 'release-notes':
                title = 'Release Notes'

            root_content += f"- [{title}]({dir_name}/)\n"

        root_content += f"""
---
**Source**: https://github.com/unionai/unionai-docs/blob/main/content/_index.md
**HTML**: https://www.union.ai/docs/{args.version}/{args.variant}/
"""

        with open(root_index, 'w', encoding='utf-8') as f:
            f.write(root_content)

    # Fix all internal links to point to the markdown twins
    if not quiet:
        print("Converting internal links to markdown-twin references...")
    fix_internal_links_post_processing(output_dir, args.variant, content_root, quiet)

    # Note: Link checking is now done in build_llm_docs.py during llms-full.txt generation
    # where it can track actual resolution failures for hierarchical references

    if not quiet:
        print(f"Processing complete. Output in: {output_dir}")
    return 0


def fix_internal_links_post_processing(output_dir: Path, variant: str,
                                       content_root: Path, quiet: bool = False):
    """Point every internal link at the markdown twin of the page it names.

    A link is authored against the Hugo SOURCE directory, so it is resolved
    against `source_dir_of()` and re-expressed relative to that same directory.
    Stage 2 resolves with the identical base, so the two stages cannot disagree
    about where a link points -- which is how `page.md` once shipped every
    cross-directory link broken (DOC-1494).
    """
    link_pattern = r'\[([^\]]*)\]\(([^)]+)\)'
    fixed_count = 0
    total_files = 0

    for llm_file in iter_pages(output_dir):
        total_files += 1
        try:
            with open(llm_file, 'r', encoding='utf-8') as f:
                content = f.read()

            original_content = content
            source_dir = source_dir_of(output_dir, llm_file, content_root)

            def replace_link(match, _source_dir=source_dir):
                nonlocal fixed_count
                link_text, link_url = match.groups()

                # Skip external links (http/https/mailto/ftp/etc)
                if re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:', link_url):
                    return match.group(0)

                # Skip anchor-only links
                if link_url.startswith('#'):
                    return match.group(0)

                # Split URL and anchor
                url_parts = link_url.split('#', 1)
                base_url = url_parts[0]
                anchor = '#' + url_parts[1] if len(url_parts) > 1 else ''

                if not base_url:  # Empty base URL means anchor-only
                    return match.group(0)

                # Already a twin reference
                if base_url.endswith(PAGE_SUFFIX):
                    return match.group(0)

                try:
                    if base_url.startswith('/'):
                        # Absolute path from the variant root
                        target_dir = (output_dir / base_url.strip('/')).resolve()
                    else:
                        target_dir = (_source_dir / base_url.rstrip('/')).resolve()

                    url_dir = url_dir_of(output_dir, target_dir)
                except (ValueError, OSError):
                    return match.group(0)

                if not url_dir:
                    # The variant root has no twin to link to.
                    return match.group(0)

                twin = page_for(output_dir, url_dir)
                if not twin.is_file():
                    return match.group(0)

                rel_path = os.path.relpath(twin, _source_dir)
                fixed_count += 1
                return f'[{link_text}]({rel_path}{anchor})'

            # Apply the replacements
            content = re.sub(link_pattern, replace_link, content)

            # Write back if changed
            if content != original_content:
                with open(llm_file, 'w', encoding='utf-8') as f:
                    f.write(content)

        except Exception as e:
            print(f"Error fixing links in {llm_file.relative_to(output_dir)}: {e}")

    if not quiet:
        print(f"Fixed {fixed_count} internal links across {total_files} files")


if __name__ == '__main__':
    exit(main())