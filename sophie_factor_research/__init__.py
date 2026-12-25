"""sophie-factor-research: factor long/short research for SOPHIE, end to end (plan: sophie-code
docs/plans/factor-ls.md).

Layers, one subpackage each as they are built:
    panel       1 data and cleaning: the point-in-time S&P 500 equity panel (built)
    (to come)   2 factors and models, 3 filters, 4 optimizer, 5 backtest (the qlib_ls engine), 6 paper trading;
                the strategy record and the viewer's Strategy page

Runs inside SOPHIE (sophie-code, quant extra): it imports SOPHIE's modules but does not depend on the
sophie-code package; installed as sophie-code's `factor` extra and found through entry points.
"""

__version__ = "0.1.0"
