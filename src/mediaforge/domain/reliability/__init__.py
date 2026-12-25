"""Domain reliability rules: error classification, retry policy, and circuit breaker.

Layer rule: Pure Python state machines and classifiers; inject settings/clock values
as explicit parameters rather than reading global config or wall clocks directly.
"""
