"""Explaining a factor strategy through NotebookLM (plan step 6).

`write_source` makes `strategies/<name>/EXPLAIN.md`: one NotebookLM source holding the strategy's record
(STRATEGY.md) after a short primer: what each layer does (strategy.LAYERS, the same text as the record and the
viewer) and what each number means. NotebookLM is then asked three fixed questions (PROMPTS): a briefing, an audio
overview and a risk manager's critique. Its answers are filed back with the strategy by `save`:

    strategies/<name>/notebooklm/briefing.md      NotebookLM's briefing, as returned
    strategies/<name>/notebooklm/critique.md      the critique
    strategy.json "explanations"                  {kind: {"file", "saved", "notebook"}}, and "audio": the file
                                                  nlm_artifacts copied into the project's notebooklm/ folder

The viewer's Factors tab shows them beside the layers. Nothing here talks to NotebookLM: SOPHIE's nlm_* tools do.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

GLOSSARY = [
    ("Rank IC", "the correlation, across stocks, between the score on a signal date and the return that followed until "
     "the next trade; averaged over all signal dates. 0.02 is a weak but real signal, 0.05 a strong one."),
    ("IC t-stat", "the mean rank IC divided by its standard error; above 2 means the ranking is unlikely to be luck."),
    ("Quintiles (Q1..Q5)", "the stocks split into five buckets by score; Q5 is held long, Q1 short. A real signal "
     "rises from Q1 to Q5."),
    ("Legs", "the long basket's and the short basket's own returns. The book earns long minus short, so a short leg "
     "that rises loses money."),
    ("Beta", "how much the book moves with the S&P 500 (SPY). Near 0 means market-neutral."),
    ("Holdout", "the last years, untouched while the strategy was designed, run ONCE at the end; the kill criteria are "
     "judged on it alone."),
    ("PSR", "probabilistic Sharpe ratio: the probability the true Sharpe is above 0 given the sample; under 0.95 a "
     "positive Sharpe is not established."),
    ("Survivors only", "the price data lacks stocks that were later delisted, so the history is missing the failures; "
     "that flatters most results, the short leg and small stocks most."),
]

PROMPTS = {
    "briefing": ("Write a briefing on this factor long/short strategy for a portfolio manager who has not seen it: "
                 "the hypothesis, how each layer works (data, factors, model, filter, portfolio, backtest), what the "
                 "in-sample comparison and the single holdout showed, the verdict and why, and the caveats that "
                 "matter most. Use the exact numbers from the record; do not add numbers it does not contain."),
    "audio": ("Explain this factor long/short strategy layer by layer for a listener who knows markets but not this "
              "study: what was tested, how the portfolio is built, what the holdout showed, and the caveats, "
              "especially survivorship. Keep every number as the record states it."),
    "critique": ("Act as a skeptical risk manager reviewing this strategy before any capital is allocated. List the "
                 "strongest objections (data, look-ahead, overfitting, the choice of variant, costs, capacity, "
                 "survivorship, what the result really bets on), say which ones the record already addresses and "
                 "which it does not, and what test would settle each open one."),
}
KINDS = ("briefing", "critique", "audio")


def write_source(st, home, store) -> Path:
    """EXPLAIN.md for the strategy (regenerates STRATEGY.md first, so the source is current)."""
    from sophie_code.core.files import atomic_write

    from sophie_factor_research.strategy import LAYERS, write_record

    record = write_record(st, home, store).read_text(encoding="utf-8")
    d = st.data
    lines = [f"# How to read the factor strategy {d['name']}", "",
             "This document explains a factor long/short stock strategy, tested by SOPHIE (a research agent) on "
             "point-in-time S&P 500 data. The first part says how such a strategy is built and how to read its "
             "numbers; the second part is the strategy's full record, every number with the id of the backtest run "
             "it came from.", "", "## The layers of a factor long/short strategy", ""]
    lines += [f"- **{title}.** {text}" for _, title, text in LAYERS]
    lines += ["", "## What the numbers mean", ""] + [f"- **{k}:** {v}" for k, v in GLOSSARY]
    lines += ["", "## The record", "", record.replace("\n# ", "\n### ", 1)]
    return atomic_write(st.folder / "EXPLAIN.md", "\n".join(lines) + "\n")


def next_steps(st, source: Path) -> str:
    """The NotebookLM steps for SOPHIE, with the three questions, shared by the tool reply and the guide."""
    name = st.data["name"]
    return (
        f"Source written: `{source}` (the record plus a primer on reading it). Next, with the NotebookLM tools:\n"
        "1. nlm_list; nlm_use the project's notebook (or nlm_create one named after the project), then "
        f"nlm_add_source `{source}`.\n"
        f"2. Briefing: nlm_ask with this question, then factor_strategy(action='save_explanation', name='{name}', "
        f"kind='briefing', text=<the answer>):\n   {PROMPTS['briefing']}\n"
        f"3. Critique: nlm_ask with this question, then save it the same way with kind='critique':\n   {PROMPTS['critique']}\n"
        f"4. Audio: nlm_generate(kind='audio', prompt=<this>):\n   {PROMPTS['audio']}\n"
        "   It takes several minutes; nlm_artifacts later copies the finished file into the project, then "
        f"factor_strategy(action='save_explanation', name='{name}', kind='audio', text=<the copied file's path>).\n"
        "If NotebookLM says it is not signed in, the user runs `notebooklm login` (open_terminal); do not retry.")


def save(st, kind: str, text: str, notebook: str = "") -> str:
    """File NotebookLM's answer (briefing, critique) or the audio file's path with the strategy."""
    from sophie_code.core.files import atomic_write

    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    text = (text or "").strip()
    if not text:
        raise ValueError("nothing to save: pass NotebookLM's answer (or, for audio, the file's path) as text")
    entry = {"saved": datetime.now().isoformat(timespec="seconds"), "notebook": notebook or None}
    if kind == "audio":
        p = Path(text)
        if not p.is_file():
            raise ValueError(f"no audio file at {text}: nlm_artifacts copies it into the project's notebooklm/ folder")
        entry["file"] = str(p)
        nlm = st.folder.parents[1] / "notebooklm"  # <project>/notebooklm, where nlm_artifacts copies finished files
        try:
            entry["project_path"] = p.resolve().relative_to(nlm.resolve()).as_posix()  # for the viewer's /projects/file
        except ValueError:
            entry["project_path"] = None
    else:
        out = atomic_write(st.folder / "notebooklm" / f"{kind}.md", text + "\n")
        entry["file"] = str(out)
    st.data.setdefault("explanations", {})[kind] = entry
    st.log(f"NotebookLM {kind} saved")
    st.save()
    return entry["file"]
