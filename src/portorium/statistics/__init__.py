"""Rule, signal-threshold and control-group statistics, measured against the random control group.

The pure functions (intervals, ratio, means, power, weights, figures and the performance,
control-group and quality computations) take values and return values. ``queries`` reads the
decision index and the signed reports as of a time; ``service`` joins the two and ``api`` serves
the result. See ``docs/statistics.md`` and ADR 0007.
"""
