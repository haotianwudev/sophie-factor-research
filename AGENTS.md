# Working on sophie-factor-research

A SOPHIE plugin (see README.md). Before any change:

1. Read docs/PLAN.md (what is being built and why) and docs/PROGRESS.md (where work stopped, newest first).
2. Read sophie-code's docs/DESIGN.md §0, "Rules for changing SOPHIE": they apply here too. In short: every tool
   reply says what comes next; SOPHIE's own wiki page about this plugin (in `F:\workspace\sophie-wiki`:
   `how-it-works/factor-research`; how to build a plugin: `how-to-develop/research-plugins`, written through `WikiStore.write_page`) is updated when
   a change makes it wrong; settings go in SOPHIE's .env; tests are offline and machine-independent; commit
   only on a green suite, files named, in one chain (`pytest && git add <paths> && git commit && git push`).
3. Each layer is a registry (factors, checks, filters, models, constraints, cost models): add an entry, never
   branch code for one case. Anything only sophie-code's core can provide becomes a generic extension point there.
   Any research starts with the checklist in that wiki, `research/rules`.
4. Every change adds a dated entry to docs/PROGRESS.md and updates README.md where users would notice.
5. **Live checks run SOPHIE from this repo's own environment**: `uv run --project F:\workspace\sophie-factor-research
   python -m sophie_code -n "<task>" --project "us factor ls" -q`. There the plugin is this working tree (editable)
   and SOPHIE is pinned by this repo's lock, so no other session's `uv sync` / `uv run` in sophie-code can swap in the
   locked GitHub copy mid-check (that happened three times on 2026-12-24). `uv lock --upgrade-package sophie-code`
   first when a core change is needed.
