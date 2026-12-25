"""Structured logging configuration, secret/cookie redaction, and crash reporting.

Layer rule: Provides `logging` setup, rotating file handlers, and UI log sinks.
Raw `print()` calls are forbidden across production packages.
"""
