"""Architectural smoke tests enforcing package layout, layer boundaries, and code hygiene."""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import mediaforge

SRC_ROOT = Path(__file__).resolve().parent.parent / "src" / "mediaforge"


def _collect_imports(directory: Path) -> set[str]:
    imports: set[str] = set()
    for py_file in directory.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module)
    return imports


def test_package_version_defined() -> None:
    assert isinstance(mediaforge.__version__, str)
    assert mediaforge.__version__.startswith("2.")


def test_skeleton_packages_importable() -> None:
    modules = [
        "mediaforge.app",
        "mediaforge.domain",
        "mediaforge.domain.models",
        "mediaforge.domain.reliability",
        "mediaforge.domain.naming",
        "mediaforge.infrastructure",
        "mediaforge.infrastructure.platform",
        "mediaforge.infrastructure.persistence",
        "mediaforge.infrastructure.process",
        "mediaforge.infrastructure.engine",
        "mediaforge.infrastructure.bridge",
        "mediaforge.infrastructure.storage",
        "mediaforge.infrastructure.logging",
        "mediaforge.application",
        "mediaforge.presentation",
        "mediaforge.presentation.theme",
        "mediaforge.presentation.models",
        "mediaforge.presentation.delegates",
        "mediaforge.presentation.shell",
        "mediaforge.presentation.views",
        "mediaforge.presentation.widgets",
    ]
    for mod in modules:
        imported = importlib.import_module(mod)
        assert imported is not None


def test_domain_layer_import_boundaries() -> None:
    forbidden_prefixes = (
        "PySide6",
        "sqlite3",
        "subprocess",
        "urllib",
        "mediaforge.infrastructure",
        "mediaforge.application",
        "mediaforge.presentation",
    )
    imports = _collect_imports(SRC_ROOT / "domain")
    violations = [imp for imp in imports if imp.startswith(forbidden_prefixes)]
    assert not violations, f"Domain layer boundary violation: {violations}"


def test_infrastructure_layer_import_boundaries() -> None:
    forbidden_prefixes = (
        "mediaforge.application",
        "mediaforge.presentation",
        "PySide6.QtWidgets",
        "PySide6.QtGui",
    )
    imports = _collect_imports(SRC_ROOT / "infrastructure")
    violations = [imp for imp in imports if imp.startswith(forbidden_prefixes)]
    assert not violations, f"Infrastructure layer boundary violation: {violations}"


def test_application_layer_import_boundaries() -> None:
    forbidden_prefixes = (
        "mediaforge.presentation",
        "PySide6.QtWidgets",
        "PySide6.QtGui",
    )
    imports = _collect_imports(SRC_ROOT / "application")
    violations = [imp for imp in imports if imp.startswith(forbidden_prefixes)]
    assert not violations, f"Application layer boundary violation: {violations}"


def test_presentation_layer_import_boundaries() -> None:
    forbidden_prefixes = (
        "sqlite3",
        "subprocess",
        "http.server",
        "mediaforge.infrastructure",
    )
    imports = _collect_imports(SRC_ROOT / "presentation")
    violations = [imp for imp in imports if imp.startswith(forbidden_prefixes)]
    assert not violations, f"Presentation layer boundary violation: {violations}"


def test_no_raw_print_calls_in_production_code() -> None:
    violations: list[str] = []
    for py_file in SRC_ROOT.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "print"
            ):
                violations.append(f"{py_file.relative_to(SRC_ROOT)}:{node.lineno}")
    assert not violations, f"Raw print() calls found in src/mediaforge: {violations}"
