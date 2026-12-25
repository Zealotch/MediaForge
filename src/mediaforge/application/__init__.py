"""Application layer: use-case orchestrators bridging domain and infrastructure.

Contains `queue_engine`, `analyzer_service`, `library_service`, and
`diagnostics_service`.
Layer rule: MAY import `domain` and `infrastructure` (and `PySide6.QtCore` only for
thread-safe signal bridges if needed). MUST NOT import `presentation` or QtWidgets.
"""
