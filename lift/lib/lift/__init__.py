"""Lift: HyprBro's power benchmark. Results ("gains") are watts per effect, measured with interleaved
A/B rounds and reported with a 95% confidence interval or as "below the noise floor".

Modules: probes (what can be measured on this machine), stats (paired rounds, CI, verdicts),
meter (one measurement window over all probes), target (a Hyprland instance: nested or live),
scenarios (built-in + components' hooks/lift), runner (rounds, busy checks, abort), gains (files,
schema, fingerprint), report, recommend, budget, cli.
"""
VERSION = "1"
SCHEMA = 1
