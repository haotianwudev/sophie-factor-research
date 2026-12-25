"""Build the point-in-time S&P 500 equity panel and register it with SOPHIE.

    uv run python -m sophie_factor_research.panel                    # full rebuild, then the qlib folder (one command
                                                                     # to schedule: prices, EDGAR, sp500_qlib)
    uv run python -m sophie_factor_research.panel --limit 20         # trial: the first 20 of today's members
    uv run python -m sophie_factor_research.panel --no-fundamentals  # no SEC access
    uv run python -m sophie_factor_research.panel --status

Uses SOPHIE's settings (SOPHIE_HOME/.env: SOPHIE_QUANT_DATA for where, SEC_USER_AGENT for EDGAR).
Exit code 1 when the build reported errors.
"""

import argparse
import sys


def main() -> int:
    from sophie_code.config import Settings, init_home
    from sophie_code.quant.home import QuantHome

    from sophie_factor_research.panel import paths
    from sophie_factor_research.panel.sync import format_status, last_status, rebuild_qlib, register_with_sophie, sync_equity_panel
    from sophie_factor_research.plugin import NEXT_QLIB

    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int, default=None, help="only the first N of today's members (a trial)")
    ap.add_argument("--no-fundamentals", action="store_true", help="skip SEC EDGAR")
    ap.add_argument("--status", action="store_true", help="print the last build and exit")
    ap.add_argument("--no-qlib", action="store_true", help="do not rebuild the qlib folder sp500_qlib")
    a = ap.parse_args()
    init_home(Settings().home)  # loads SOPHIE's .env into the environment
    home = QuantHome.from_settings(Settings())
    panel, sync_dir = paths(home.data_dir)
    if a.status:
        print(format_status(last_status(sync_dir)))
        return 0
    m = sync_equity_panel(limit=a.limit, fundamentals=not a.no_fundamentals, panel=panel, sync_dir=sync_dir)
    print("registered with SOPHIE:", ", ".join(register_with_sophie(home, panel, sync_dir)))
    print(format_status(m))
    print(NEXT_QLIB if (a.no_qlib or a.limit) else rebuild_qlib(home))
    return 1 if m.get("errors") else 0


if __name__ == "__main__":
    sys.exit(main())
