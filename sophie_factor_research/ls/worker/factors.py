"""The factor registry: each factor is a qlib expression, the sign that makes "higher = expected to do better",
the qlib fields it needs, and one line on what it captures. Plain data, imported by both SOPHIE's side (to check
a spec) and the worker (to compute it); it must import nothing.

Prices in the qlib folder are adjusted; `$close / $factor` is the raw price, so a market value is
`$close / $factor * $shares`. To add a factor: one entry here (and a test).
"""

FACTORS: dict[str, dict] = {
    # price and volume (every panel has these)
    "mom_12_1": {"expr": "Ref($close, 21) / Ref($close, 252) - 1", "sign": 1, "needs": ["close"],
                 "about": "12-month momentum skipping the last month (Jegadeesh-Titman)"},
    "rev_1m": {"expr": "$close / Ref($close, 21) - 1", "sign": -1, "needs": ["close"],
               "about": "1-month return, bought back: short-term reversal"},
    "lowvol_60": {"expr": "Std($close / Ref($close, 1) - 1, 60)", "sign": -1, "needs": ["close"],
                  "about": "60-day volatility, low is good: the low-volatility anomaly"},
    "max_21": {"expr": "Max($close / Ref($close, 1) - 1, 21)", "sign": -1, "needs": ["close"],
               "about": "largest daily gain in a month, low is good: lottery-like stocks underperform"},
    "illiq_21": {"expr": "Mean(Abs($close / Ref($close, 1) - 1) / ($close * $volume + 1), 21) * 1e9", "sign": 1,
                 "needs": ["close", "volume"], "about": "Amihud illiquidity (price impact per dollar traded)"},
    "dollar_vol": {"expr": "Log(Mean($close * $volume, 63) + 1)", "sign": -1, "needs": ["close", "volume"],
                   "about": "3-month average dollar volume, small is good: a size proxy without shares"},
    # fundamentals (need the panel's EDGAR fields)
    "bm": {"expr": "$equity / ($close / $factor * $shares)", "sign": 1, "needs": ["close", "factor", "equity", "shares"],
           "about": "book-to-market: value"},
    "ep": {"expr": "$net_income / ($close / $factor * $shares)", "sign": 1, "needs": ["close", "factor", "net_income", "shares"],
           "about": "earnings yield: value"},
    "roe": {"expr": "$net_income / $equity", "sign": 1, "needs": ["net_income", "equity"],
            "about": "return on equity: quality / profitability"},
    "gp_a": {"expr": "$gross_profit / $assets", "sign": 1, "needs": ["gross_profit", "assets"],
             "about": "gross profit to assets (Novy-Marx): quality"},
    "asset_growth": {"expr": "$assets / Ref($assets, 252) - 1", "sign": -1, "needs": ["assets"],
                     "about": "1-year asset growth, low is good: the investment factor"},
    "accruals": {"expr": "($net_income - $cfo) / $assets", "sign": -1, "needs": ["net_income", "cfo", "assets"],
                 "about": "accruals (earnings not backed by cash), low is good (Sloan)"},
    "size": {"expr": "Log($close / $factor * $shares)", "sign": -1, "needs": ["close", "factor", "shares"],
             "about": "log market value, small is good: size"},
}

DEFAULT_FACTORS = ["mom_12_1", "rev_1m", "lowvol_60", "max_21"]
# The style factors every backtest measures the book's exposure to (what it really bets on), when the qlib folder has
# their fields: market value, momentum, volatility, short-term reversal, earnings yield, book-to-market.
EXPOSURE_FACTORS = ["size", "mom_12_1", "lowvol_60", "rev_1m", "ep", "bm"]

# External factor returns (the `us_factors` dataset, sophie_factor_research/external.py): named sets of its columns,
# used by a backtest's attribution (`attribution`) and as time-series risk models (`optimizer.risk_model`).
JKP_THEMES = ["accruals", "debt_issuance", "investment", "low_leverage", "low_risk", "momentum", "profit_growth",
              "profitability", "quality", "seasonality", "short_term_reversal", "size", "value"]
FACTOR_SETS: dict[str, dict] = {
    "capm": {"columns": ["mkt_rf"], "about": "the market (Fama-French Mkt-RF)"},
    "ff3": {"columns": ["mkt_rf", "smb", "hml"], "about": "Fama-French 3: market, size, value"},
    "ff5_mom": {"columns": ["mkt_rf", "smb", "hml", "rmw", "cma", "mom"],
                "about": "Fama-French 5 + momentum: market, size, value, profitability, investment, momentum"},
    "aqr": {"columns": ["mkt_rf", "smb", "hml", "mom", "qmj", "bab"],
            "about": "FF3 + momentum + AQR quality-minus-junk and betting-against-beta"},
    "jkp_themes": {"columns": ["mkt_rf"] + [f"jkp_{t}" for t in JKP_THEMES],
                   "about": "market + the 13 JKP themes (Jensen-Kelly-Pedersen; data to 2025-12-31)"},
}
DEFAULT_ATTRIBUTION = ["capm", "ff5_mom"]
