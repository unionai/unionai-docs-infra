---
paths:
  - "tools/api_generator/**"
  - "tools/api_*.py"
  - "Makefile.api.sdk"
  - "Makefile.api.plugins"
---

# The API reference generator

The generator writes most of `unionai-docs`' `content/api-reference/` from SDK and plugin
docstrings. **Editing a generated page is always wrong**: the next regeneration silently reverts it.
A wrong page is fixed in the **docstring upstream** (`flyte-sdk` or the plugin package) or here in
the generator, then regenerated.

- `make check-api-docs` is the drift gate — it fails if committed output no longer matches the
  installed packages.
- `make update-api-docs` regenerates.
- `api-packages.toml` (in `unionai-docs`) is the registry. Per-package flags the generator must
  respect: `frozen` (skip regen and drift checks entirely), `variants`, `output_folder`, Hugo
  `weight`, and pinned `install` specifiers where a released version pair is broken.

**Prose that *cites* a changed symbol is a separate problem.** A change to the public surface can
ripple into the hand-written guides, and no drift check catches that.
