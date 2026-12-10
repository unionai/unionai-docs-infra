---
paths:
  - "config.union.toml"
  - "config.flyte.toml"
  - "hugo.ver.toml"
  - "layouts/shortcodes/variant.html"
---

# Variant and version machinery

How pages *use* variants is `unionai-docs`' rule (`.claude/rules/variants-and-versions.md` there).
This is what the machinery here guarantees.

## Variants

Every page declares its variants in front matter with both signs (`variants: +flyte +union`,
`-flyte +union`). A page that is neither allowed nor excluded warns at build time; silence is not
the default.

The `variant` shortcode takes a bare space-separated list of the variants that *may* see the block.
Two behaviors that have bitten pages:

- **Naming every variant guards nothing.** `{{< variant flyte union >}}` is equivalent to plain
  top-level markdown.
- **Variant blocks do not nest.** An inner gated block is a build error, and the message names
  whatever construct sits at the failure point rather than the enclosing wrapper.

## Versions

**Content is versioned; chrome is promoted.** A cut snapshots content only. Theme and build changes
here reach every version at once through the submodule pointer, and need no cut.

A merged page is live on **`/docs/latest`**, not `/docs/v2`. `/docs/v2` is the newest *cut*. A 404
on the stable URL right after merging is expected, not a failed deploy.
