"""Layer 3's filters: which index members may be held on a signal date. Each is a qlib expression, a comparison and
a default threshold; `params.filters` overrides a threshold or turns a filter off (false). Plain data, imported by
SOPHIE's side (checks, the guide) and the worker; it must import nothing.

Prices in the qlib folder are adjusted: `$close / $factor` is the raw price, `$close * $volume` the dollars traded.
"""

FILTERS: dict[str, dict] = {
    "min_price": {"expr": "$close / $factor", "op": ">=", "default": 5.0, "needs": ["close", "factor"],
                  "about": "raw price at least $5 (no penny stocks: wide spreads, hard to borrow)"},
    "min_dollar_vol": {"expr": "Mean($close * $volume, 20)", "op": ">=", "default": 20e6, "needs": ["close", "volume"],
                       "about": "average dollars traded over 20 days at least $20M (the book can trade it)"},
    "min_history": {"expr": "Count($close, 252)", "op": ">=", "default": 252, "needs": ["close"],
                    "about": "a full year of prices (the factors' lookbacks are filled; no fresh listings)"},
    "has_sector": {"expr": "$sector", "op": "notna", "default": True, "needs": ["sector"],
                   "about": "a known sector (needed to neutralize by sector; former members have none)"},
}


def resolve(spec_filters: dict | None) -> dict[str, object]:
    """{filter: threshold} actually applied: the defaults, overridden by the spec; false turns one off."""
    out = {}
    for name, f in FILTERS.items():
        v = (spec_filters or {}).get(name, f["default"])
        if v is False or v is None:
            continue
        out[name] = v
    return out
