"""OS-specific platform abstractions (Windows-first v2.0, Linux-ready interface).

Layer rule: Encapsulates all OS calls (process flags, shell reveal/open, app ID,
portable/standard data dirs, executable suffixes). No other layer may branch on OS.
"""
