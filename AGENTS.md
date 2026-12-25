# Working on sophie-factor-research

A SOPHIE plugin (see README.md). Before any change:

1. Read docs/PLAN.md (what is being built and why) and docs/PROGRESS.md (where work stopped, newest first).
2. Read sophie-code's docs/DESIGN.md §0, "Rules for changing SOPHIE": they apply here too. In short: every tool
   reply says what comes next; SOPHIE's own wiki page about this plugin (sophie-code
   docs/sophie-wiki/wiki/how-it-works/factor-research.md (how to build a plugin: how-to-develop/research-plugins), written through `WikiStore.write_page`) is updated when
   a change makes it wrong; settings go in SOPHIE's .env; tests are offline and machine-independent; commit
   only on a green suite, files named, in one chain (`pytest && git add <paths> && git commit && git push`).
3. Each layer is a registry (factors, checks, filters, models, constraints, cost models): add an entry, never
   branch code for one case. Anything only sophie-code's core can provide becomes a generic extension point there.
4. Every change adds a dated entry to docs/PROGRESS.md and updates README.md where users would notice.
