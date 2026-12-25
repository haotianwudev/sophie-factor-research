"""sophie-factor-research: factor long/short research for SOPHIE, end to end (plan: sophie-code
docs/plans/factor-ls.md).

Layers, one subpackage each as they are built:
    panel       1 data and cleaning: the point-in-time S&P 500 equity panel
    ls          2-5 the qlib_ls engine: factors, the composite, membership filter, quantile portfolio, backtest;
                factor reports (more models, filters, the optimizer: plan step 5)
    (to come)   6 paper trading; the strategy record and the viewer's Strategy page

Runs inside SOPHIE (sophie-code, quant extra): it imports SOPHIE's modules but does not depend on the
sophie-code package; installed as sophie-code's `factor` extra and found through entry points.
"""

__version__ = "0.10.0"
