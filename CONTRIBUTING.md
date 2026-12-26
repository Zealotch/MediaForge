# Contributing to MediaForge

Thank you for your interest in contributing to MediaForge!

## Development Setup (Windows / PowerShell)

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install --upgrade pip
.\venv\Scripts\python.exe -m pip install -e ".[dev]"
.\scripts\fetch_binaries.ps1
```

## Quality Gates

Every pull request must pass all three checks cleanly with zero warnings or errors:

```powershell
.\venv\Scripts\python.exe -m ruff check src tests
.\venv\Scripts\python.exe -m mypy src
.\venv\Scripts\python.exe -m pytest -v
```

For headless environments (CI), set `QT_QPA_PLATFORM=offscreen`.

## Architectural Rules

Strict layer boundaries are enforced automatically by `tests/test_smoke.py`:

| Layer | Allowed Imports | Forbidden Imports |
| --- | --- | --- |
| `domain/` | Python stdlib only | `PySide6`, `sqlite3`, `subprocess`, `urllib`, other app layers |
| `infrastructure/` | stdlib, `domain/`, `Pillow`, `platformdirs` | `application/`, `presentation/`, `QtWidgets`, `QtGui` |
| `application/` | stdlib, `domain/`, `infrastructure/`, `PySide6.QtCore` | `presentation/`, `QtWidgets`, `QtGui` |
| `presentation/` | stdlib, `domain/`, `application/`, `PySide6` | `infrastructure/`, `sqlite3`, `subprocess` |

Additional invariants:
- **Zero `print()` statements** inside `src/mediaforge/` — use structured `logging`.
- **Strictly cookie-free:** Never add browser cookie extraction or `--cookies-from-browser`.
- **MIT-compatible dependencies only:** Do not introduce GPL Python UI libraries.
- Never commit binary executables (`bin/*.exe`) or runtime data (`data/`).

## Pull Request Checklist

- Add or update unit/integration tests covering your change.
- Run `ruff format src tests` before committing.
- Keep commits focused and well-described (Conventional Commits style).
