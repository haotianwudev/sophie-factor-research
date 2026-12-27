"""Follow the consistent winners: each quarter rank every 13F filer by how its copied book did against the market in the
past, copy the best ones for a quarter, repeat. Everything a quarter uses was known when it starts.

    python -m sophie_factor_research.form13f.follow            # rolling test over the grid, then the current portfolio

Inputs in <SOPHIE_QUANT_DATA>/form13f/follow/ (one row of `books` = one of a filer's largest stocks):
    levels.parquet   index date, one column per CUSIP: total return level (a dead stock stays at its last value)
    books.parquet    cik, manager, period, cusip, ticker, small (True = the higher trading cost), known at the deadline
    market.parquet   index date, columns market and rf: daily returns
    follow.toml      optional: any key of DEFAULTS
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

DEFAULTS = {
    "tops": [0.01, 0.02, 0.05, 0.10, 0.20],  # share of the ranked filers to follow
    "horizons": [4, 8, 12, 20],              # quarters of record a filer is ranked on
    "rules": ["lead", "wins"],               # a key of RULES
    "track": 8,                              # quarters of its own past a setting needs before it can be chosen
    "min_funds": 5,
    "cost_large": 0.0010, "cost_small": 0.0050,  # one way, as a share of what is traded
    "lag_days": 46,                          # days after the quarter's end when every filing is public
    "random_draws": 200,
}
OUT = "form13f_follow.json"  # in SOPHIE_HOME/quant, where the viewer looks
YEAR = 252


def _sharpe(s1, s2, n):
    m = s1 / n
    sd = np.sqrt(np.maximum(s2 / n - m * m, 0))
    return np.where(sd > 0, m / np.where(sd > 0, sd, 1) * np.sqrt(YEAR), np.nan)


@dataclass
class Record:
    """Each filer's copied book, a quarter at a time: sums of daily excess returns and their squares (NaN = no book)."""
    s1: np.ndarray  # quarters x filers
    s2: np.ndarray
    m1: np.ndarray  # quarters: the market's
    m2: np.ndarray
    n: np.ndarray   # days in the quarter

    def lead(self, a: int, b: int) -> np.ndarray:
        """Sharpe over quarters a..b-1 minus the market's; NaN for a filer missing in any of them."""
        n = self.n[a:b].sum()
        return _sharpe(self.s1[a:b].sum(0), self.s2[a:b].sum(0), n) - _sharpe(self.m1[a:b].sum(), self.m2[a:b].sum(), n)


def rule_lead(rec: Record, q: int, h: int) -> np.ndarray:
    return rec.lead(q - h, q)


def rule_wins(rec: Record, q: int, h: int) -> np.ndarray:
    """Share of one-year stretches (a step each quarter) with a higher Sharpe than the market; ties by the whole lead."""
    w = np.array([rec.lead(a, a + 4) for a in range(q - h, q - 3)])
    lead = rec.lead(q - h, q)
    return np.where(np.isfinite(lead), (w > 0).mean(0) + 1e-3 * np.tanh(np.nan_to_num(lead)), np.nan)


RULES = {"lead": rule_lead, "wins": rule_wins}


class Follow:
    def __init__(self, levels: pd.DataFrame, books: pd.DataFrame, market: pd.DataFrame, cfg: dict | None = None) -> None:
        self.cfg = {**DEFAULTS, **(cfg or {})}
        unknown = set(self.cfg) - set(DEFAULTS)
        if unknown or set(self.cfg["rules"]) - set(RULES):
            raise ValueError(f"unknown setting: {sorted(unknown) or self.cfg['rules']}; settings are {sorted(DEFAULTS)}, rules {sorted(RULES)}")
        self.days = levels.index
        self.X = levels.to_numpy(dtype="float64")
        self.cusips = levels.columns
        col = {c: i for i, c in enumerate(levels.columns)}
        self.books = books[books["cusip"].isin(col)]
        self.mk = (market["market"] - market["rf"]).reindex(self.days).fillna(0.0).to_numpy()
        self.rf = market["rf"].reindex(self.days).fillna(0.0).to_numpy()
        self.ciks = np.sort(self.books["cik"].unique())
        at = {c: i for i, c in enumerate(self.ciks)}
        last = len(self.days) - 1
        self.periods, self.start, self.W = [], [], []
        for p, g in self.books.groupby("period"):
            i = int(self.days.searchsorted(p + pd.Timedelta(days=self.cfg["lag_days"]), side="right"))
            if i >= last:  # not public yet, or no day to hold it
                continue
            w = np.zeros((len(col), len(self.ciks)), dtype="float32")
            w[[col[c] for c in g["cusip"]], [at[c] for c in g["cik"]]] = 1.0
            live = np.isfinite(self.X[i]) & (self.X[i] > 1e-6)
            w[~live] = 0
            n = w.sum(0)
            self.periods.append(p)
            self.start.append(i)
            self.W.append(w / np.where(n > 0, n, 1))
        self.stop = self.start[1:] + [last]
        small = self.books.groupby("cusip")["small"].last()
        self.cost = np.where(small.reindex(levels.columns).fillna(True).astype(bool), self.cfg["cost_small"], self.cfg["cost_large"])
        self.has = [w.sum(0) > 0 for w in self.W]  # which filers have a book, by quarter
        self._paths: dict[int, np.ndarray] = {}
        self._ranked: dict[tuple, np.ndarray] = {}
        self.rec = self._record()

    def _path(self, q: int) -> np.ndarray:
        """Every stock's value over the quarter, 1.0 at the start (no price = cash)."""
        if q not in self._paths:
            Y = self.X[self.start[q]: self.stop[q] + 1]
            with np.errstate(all="ignore"):
                self._paths[q] = np.nan_to_num(Y / Y[0], nan=1.0, posinf=1.0, neginf=1.0)
        return self._paths[q]

    def _record(self) -> Record:
        k = len(self.periods)
        s1, s2 = np.full((k, len(self.ciks)), np.nan), np.full((k, len(self.ciks)), np.nan)
        m1, m2, n = np.zeros(k), np.zeros(k), np.zeros(k)
        before = np.zeros_like(self.W[0])
        for q in range(k):
            w, Y = self.W[q], self._path(q)
            V = Y @ w
            has = self.has[q]
            with np.errstate(all="ignore"):
                r = V[1:] / V[:-1] - 1
            r[0] -= self.cost @ np.abs(w - before)
            before = w * Y[-1][:, None]
            before = before / np.where(before.sum(0) > 0, before.sum(0), 1)
            a, b = self.start[q] + 1, self.stop[q] + 1
            e, z = r - self.rf[a:b, None], self.mk[a:b]
            s1[q, has], s2[q, has] = e[:, has].sum(0), (e[:, has] ** 2).sum(0)
            m1[q], m2[q], n[q] = z.sum(), (z ** 2).sum(), len(z)
        return Record(s1, s2, m1, m2, n)

    def choose(self, q: int, top: float, horizon: int, rule: str) -> np.ndarray:
        """Column numbers of the filers to follow in quarter q, best first. Uses quarters before q and q's filings only."""
        if q < horizon:
            return np.array([], dtype=int)
        key = (q, horizon, rule)
        if key not in self._ranked:
            score = np.where(self.has[q], RULES[rule](self.rec, q, horizon), np.nan)
            self._ranked[key] = np.argsort(-np.where(np.isfinite(score), score, -np.inf), kind="stable")[: int(np.isfinite(score).sum())]
        order = self._ranked[key]
        return order[: max(self.cfg["min_funds"], int(round(top * len(order))))]

    def hold(self, picks: dict[int, np.ndarray]) -> pd.Series:
        """Daily return after costs of a book that in each quarter copies picks[q], every filer with equal money."""
        parts, before = [], np.zeros(len(self.cusips))
        for q in sorted(picks):
            w = self.W[q][:, picks[q]].mean(1).astype("float64")
            on, Y = np.flatnonzero(w), self._path(q)
            v = Y[:, on] @ w[on]
            r = v[1:] / v[:-1] - 1
            r[0] -= self.cost @ np.abs(w - before)
            before = w * Y[-1] / v[-1]
            parts.append(pd.Series(r, index=self.days[self.start[q] + 1: self.stop[q] + 1]))
        return pd.concat(parts)

    def cells(self) -> list[tuple]:
        c = self.cfg
        # over one year the two rules are the same rule
        return [(t, h, r) for h in c["horizons"] for r in c["rules"] for t in c["tops"] if not (h <= 4 and r != c["rules"][0])]

    def stats(self, r: pd.Series) -> dict:
        i = self.days.get_indexer(r.index)
        e, m = r.to_numpy() - self.rf[i], self.mk[i]
        sh = lambda x: float(x.mean() / x.std() * np.sqrt(YEAR))  # noqa: E731
        gr = lambda x: float((1 + x).prod() ** (YEAR / len(x)) - 1)  # noqa: E731
        eq = (1 + r).cumprod().to_numpy()
        h = len(r) // 2
        return {"sharpe": sh(e), "market_sharpe": sh(m), "ret": gr(r.to_numpy()), "market_ret": gr(m + self.rf[i]), "vol": float(e.std() * np.sqrt(YEAR)),
                "worst_fall": float((eq / np.maximum.accumulate(eq) - 1).min()), "half1": sh(e[:h]) - sh(m[:h]), "half2": sh(e[h:]) - sh(m[h:]),
                "from": f"{r.index[0]:%Y-%m-%d}", "to": f"{r.index[-1]:%Y-%m-%d}"}

    def run(self) -> dict:
        """The rolling test. Every setting on the same dates, then the honest line: each quarter use the setting whose own
        past (quarters before this one) has the best Sharpe lead over the market."""
        c, k, cells = self.cfg, len(self.periods), self.cells()
        first = max(c["horizons"])
        if k <= first + 1:
            raise ValueError(f"{k} quarters stored: the longest horizon needs more than {first + 1}")
        picks = {x: {q: self.choose(q, *x) for q in range(x[1], k)} for x in cells}
        ret = {x: self.hold(picks[x]) for x in cells}
        day = self.days[self.start[first] + 1]
        rolling, used = {}, []
        for q in range(first, k):
            past = {x: self.stats(r[: self.days[self.start[q]]]) for x, r in ret.items() if q - x[1] >= c["track"]}
            best = max(past, key=lambda x: past[x]["sharpe"] - past[x]["market_sharpe"])
            rolling[q] = picks[best][q]
            used.append({"from": f"{self.days[self.start[q]]:%Y-%m-%d}", "top": best[0], "horizon": best[1], "rule": best[2], "funds": len(rolling[q])})
        self.now = rolling[k - 1]
        main = self.hold(rolling)
        everyone = self.hold({q: np.flatnonzero(self.has[q]) for q in range(first, k)})
        rng, draws = np.random.default_rng(0), []
        pool = {q: self.choose(q, 1.0, used[q - first]["horizon"], "lead") for q in range(first, k)}  # same record length, any filer
        for _ in range(c["random_draws"]):
            draws.append(self.stats(self.hold({q: rng.choice(pool[q], len(rolling[q]), replace=False) for q in rolling}))["sharpe"])
        s = self.stats(main)
        table = [{"top": x[0], "horizon": x[1], "rule": x[2], "funds": round(float(np.mean([len(v) for q, v in picks[x].items() if q >= first])), 1),
                  **self.stats(ret[x][day:])} for x in cells]
        lead = [t["sharpe"] - t["market_sharpe"] for t in table]
        passed = s["sharpe"] > s["market_sharpe"] and s["half1"] > 0 and s["half2"] > 0
        self.series = {"rolling": main, "everyone": everyone, "market": pd.Series(self.mk + self.rf, index=self.days)[main.index]}
        self.returns = ret
        return {"config": c, "rolling": s, "used": used, "everyone": self.stats(everyone), "cells": table, "cells_ahead": sum(x > 0 for x in lead),
                "beats_random": float(np.mean([s["sharpe"] > d for d in draws])) if draws else None, "passed": passed}

    def persistence(self, years: int = 5) -> dict:
        """Who wins and for how long. A filer wins a stretch when its Sharpe beats the market's over it. Every stretch
        starts at each possible quarter, and every rate is set beside what the same quarters give without any skill.
        - share: how many win a stretch of 1, 2, 3, 5 years
        - streaks: how many win n separate years in a row; luck = the product of those filers' own yearly win rates
        - fade: the winners of one year, 1..n years later, beside everyone present in the same years
        - after: the best `top` on a record of `horizon`, in the year that follows, beside every ranked filer"""
        c, k, rec = self.cfg, len(self.periods), self.rec
        won = lambda x: np.where(np.isfinite(x), x > 0, np.nan)  # noqa: E731
        year = {a: rec.lead(a, a + 4) for a in range(k - 3)}
        share = []
        for h in c["horizons"]:
            v = [np.nanmean(won(rec.lead(a, a + h))) for a in range(k - h + 1)]
            share.append({"quarters": h, "win": float(np.mean(v)), "low": float(min(v)), "high": float(max(v)), "stretches": len(v)})
        streaks, fade = [], []
        for n in range(1, years + 1):
            real, luck = [], []
            for a in range(k - 4 * n + 1):
                w = np.array([won(year[a + 4 * i]) for i in range(n)])
                w = w[:, np.isfinite(w).all(0)]
                if w.shape[1] >= 30:
                    real.append(w.all(0).mean())
                    luck.append(w.mean(1).prod())
            if real:
                streaks.append({"years": n, "real": float(np.mean(real)), "luck": float(np.mean(luck)), "starts": len(real)})
            win, lose, every, lead = [], [], [], []
            for a in range(k - 4 * n - 3):
                x, y = year[a], year[a + 4 * n]
                ok = np.isfinite(x) & np.isfinite(y)
                if ok.sum() >= 30 and 0 < (x[ok] > 0).sum() < ok.sum():
                    win.append((y[ok & (x > 0)] > 0).mean())
                    lose.append((y[ok & (x <= 0)] > 0).mean())
                    every.append((y[ok] > 0).mean())
                    lead.append(y[ok & (x > 0)].mean() - y[ok].mean())
            if win:
                fade.append({"years_later": n, "winners": float(np.mean(win)), "losers": float(np.mean(lose)), "everyone": float(np.mean(every)),
                             "lead": float(np.mean(lead)), "starts": len(win)})
        after = []
        for h in c["horizons"]:
            for t in c["tops"]:
                a_, b_, d_ = [], [], []
                for q in range(h, k - 3):
                    y, f, every = year[q], self.choose(q, t, h, c["rules"][0]), self.choose(q, 1.0, h, c["rules"][0])
                    if np.isfinite(y[f]).any():
                        a_.append(np.nanmean(won(y[f])))
                        b_.append(np.nanmean(won(y[every])))
                        d_.append(np.nanmean(y[f]) - np.nanmean(y[every]))
                if a_:
                    after.append({"top": t, "horizon": h, "win": float(np.mean(a_)), "everyone": float(np.mean(b_)), "lead": float(np.mean(d_)),
                                  "better": float(np.mean(np.array(d_) > 0)), "starts": len(a_)})
        return {"from": f"{self.days[self.start[0]]:%Y-%m-%d}", "filers": float(np.mean([np.isfinite(x).sum() for x in year.values()])), "share": share, "streaks": streaks, "fade": fade, "after": after}

    def portfolio(self) -> dict:
        """What the rolling line holds now: the filers and the stocks with their weights at the start of the quarter."""
        q, f = len(self.periods) - 1, self.now
        b = self.books[self.books["period"] == self.periods[q]]
        name = b.drop_duplicates("cik").set_index("cik")["manager"]
        tick = b.drop_duplicates("cusip").set_index("cusip")["ticker"]
        w = pd.Series(self.W[q][:, f].mean(1), index=self.cusips)
        w = w[w > 0].sort_values(ascending=False)
        n = (self.W[q][:, f] > 0).sum(1)
        n = pd.Series(n, index=self.cusips)
        return {"period": f"{self.periods[q]:%Y-%m-%d}", "since": f"{self.days[self.start[q]]:%Y-%m-%d}",
                "funds": [{"cik": int(self.ciks[i]), "name": str(name.get(self.ciks[i], ""))} for i in f],
                "stocks": [{"cusip": c, "ticker": str(tick.get(c) or ""), "weight": float(x), "funds": int(n[c])} for c, x in w.items()]}


def load(root: Path) -> Follow:
    import tomllib

    d = Path(root) / "follow"
    missing = [f for f in ("levels", "books", "market") if not (d / f"{f}.parquet").is_file()]
    if missing:
        raise ValueError(f"no {', '.join(missing)}.parquet in {d}")
    cfg = tomllib.loads((d / "follow.toml").read_text(encoding="utf-8")) if (d / "follow.toml").is_file() else {}
    return Follow(*(pd.read_parquet(d / f"{f}.parquet") for f in ("levels", "books", "market")), cfg)


def publish(home, root: Path) -> dict:
    """Run the test and put the result where the viewer reads it."""
    f = load(root)
    res = f.run()
    eq = pd.DataFrame(f.series)
    eq = (1 + eq).cumprod()
    eq = eq.iloc[sorted({*range(0, len(eq), max(1, len(eq) // 400)), len(eq) - 1})]
    out = {**res, "built": pd.Timestamp.now().isoformat(timespec="seconds"), "portfolio": f.portfolio(), "persistence": f.persistence(),
           "equity": {c: [[f"{d:%Y-%m-%d}", round(float(v), 4)] for d, v in eq[c].items()] for c in eq}}
    p = Path(home.root) / OUT
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(out), encoding="utf-8")
    tmp.replace(p)
    return out


def saved(home) -> dict | None:
    p = Path(home.root) / OUT
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def to_text(r: dict) -> str:
    """Markdown for SOPHIE and the command line."""
    s, e, u = r["rolling"], r["everyone"], r["used"][-1]
    L = [f"# Follow the consistent winners: {'PASSED' if r['passed'] else 'FAILED'} its rolling test",
         f"{s['from']} to {s['to']}, after costs, settings chosen each quarter on the past only.",
         "| | Sharpe | return a year | worst fall |", "|---|---|---|---|",
         f"| rolling strategy | {s['sharpe']:.2f} | {s['ret']:.1%} | {s['worst_fall']:.0%} |",
         f"| market | {s['market_sharpe']:.2f} | {s['market_ret']:.1%} | |",
         f"| every filer copied | {e['sharpe']:.2f} | {e['ret']:.1%} | {e['worst_fall']:.0%} |",
         f"Sharpe lead in the first / second half: {s['half1']:+.2f} / {s['half2']:+.2f}. Settings ahead of the market: {r['cells_ahead']} of {len(r['cells'])}. "
         + (f"Better than {r['beats_random']:.1%} of random choices of as many filers." if r["beats_random"] is not None else ""),
         "", "| follow | horizon | rule | filers | Sharpe | lead | return |", "|---|---|---|---|---|---|---|"]
    L += [f"| top {c['top']:.0%} | {c['horizon'] / 4:g}y | {c['rule']} | {c['funds']:g} | {c['sharpe']:.2f} | {c['sharpe'] - c['market_sharpe']:+.2f} | {c['ret']:.1%} |" for c in r["cells"]]
    w = r["persistence"]
    L += ["", f"## Who wins, and for how long (from {w['from']}, about {w['filers']:,.0f} filers a year; a win = a higher Sharpe than the market)",
          "Win a stretch of: " + "; ".join(f"{x['quarters'] / 4:g}y {x['win']:.0%} ({x['low']:.0%} to {x['high']:.0%})" for x in w["share"]),
          "Win n years in a row (luck alone): " + "; ".join(f"{x['years']}: {x['real']:.1%} ({x['luck']:.1%})" for x in w["streaks"]),
          "One year's winners later, win rate (everyone's): " + "; ".join(f"+{x['years_later']}y {x['winners']:.0%} ({x['everyone']:.0%})" for x in w["fade"]),
          "", "| best | on a record of | win the next year | every ranked filer | Sharpe lead over them | better in |", "|---|---|---|---|---|---|"]
    L += [f"| {x['top']:.0%} | {x['horizon'] / 4:g}y | {x['win']:.0%} | {x['everyone']:.0%} | {x['lead']:+.2f} | {x['better']:.0%} of {x['starts']} |" for x in w["after"]]
    p = r["portfolio"]
    L += ["", f"Now (holdings of {p['period']}, from {p['since']}; top {u['top']:.0%}, {u['horizon'] / 4:g} years, {u['rule']}): {len(p['funds'])} filers, {len(p['stocks'])} stocks. Largest: "
          + ", ".join(f"{x['ticker'] or x['cusip']} {x['weight']:.1%}" for x in p["stocks"][:15])]
    return "\n".join(L)


def main() -> int:
    import sys

    from sophie_code.config import Settings, init_home
    from sophie_code.quant.home import QuantHome

    from . import folder

    sys.stdout.reconfigure(encoding="utf-8")
    init_home(Settings().home)  # loads SOPHIE's .env into the environment
    home = QuantHome.from_settings(Settings())
    print(to_text(publish(home, folder(home.data_dir))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
