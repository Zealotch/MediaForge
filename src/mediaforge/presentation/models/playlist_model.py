"""Virtualized Qt Model/View data model & proxy filter for playlists (1,000+ items)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from enum import IntEnum
from typing import Any

from PySide6.QtCore import (
    QAbstractListModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QSortFilterProxyModel,
    Qt,
    Signal,
)

from mediaforge.domain.models import PlaylistItem, PrecheckResult, PrecheckState

ModelIndex = QModelIndex | QPersistentModelIndex


class PlaylistRoles(IntEnum):
    """Custom Qt roles exposed by PlaylistListModel."""

    ITEM = int(Qt.ItemDataRole.UserRole) + 1
    PRECHECK = int(Qt.ItemDataRole.UserRole) + 2
    CHECKED = int(Qt.ItemDataRole.UserRole) + 3
    AVAILABLE = int(Qt.ItemDataRole.UserRole) + 4


class PlaylistListModel(QAbstractListModel):
    """High-performance virtualized list model backing playlist QListView."""

    selection_count_changed = Signal(int, int)  # (selected_count, total_count)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[PlaylistItem] = []
        self._prechecks: dict[str, PrecheckResult] = {}
        self._checked_rows: set[int] = set()

    def rowCount(self, parent: ModelIndex = QModelIndex()) -> int:  # noqa: N802, B008
        if parent.isValid():
            return 0
        return len(self._items)

    def data(self, index: ModelIndex, role: int = int(Qt.ItemDataRole.DisplayRole)) -> Any:
        if not index.isValid():
            return None
        row = index.row()
        if row < 0 or row >= len(self._items):
            return None

        item = self._items[row]
        precheck = self._prechecks.get(item.media_id)

        if role == Qt.ItemDataRole.DisplayRole:
            return item.title
        if role == PlaylistRoles.ITEM:
            return item
        if role == PlaylistRoles.PRECHECK:
            return precheck
        if role == PlaylistRoles.CHECKED:
            return row in self._checked_rows
        if role == PlaylistRoles.AVAILABLE:
            return item.available
        return None

    def load_items(
        self,
        items: Sequence[PlaylistItem],
        prechecks: dict[str, PrecheckResult] | None = None,
    ) -> None:
        """Reset model with new playlist entries and auto-select downloadable new/missing items."""
        self.beginResetModel()
        self._items = list(items)
        self._prechecks = dict(prechecks) if prechecks else {}
        self._checked_rows.clear()

        for row, item in enumerate(self._items):
            if not item.available:
                continue
            pre = self._prechecks.get(item.media_id)
            if pre is not None and pre.state in (
                PrecheckState.ALREADY_DOWNLOADED,
                PrecheckState.ALREADY_IN_QUEUE,
            ):
                continue
            self._checked_rows.add(row)

        self.endResetModel()
        self.selection_count_changed.emit(len(self._checked_rows), len(self._items))

    def is_selectable(self, row: int) -> bool:
        if row < 0 or row >= len(self._items):
            return False
        return self._items[row].available

    def toggle_row(self, row: int) -> bool:
        if not self.is_selectable(row):
            return False
        if row in self._checked_rows:
            self._checked_rows.remove(row)
        else:
            self._checked_rows.add(row)
        idx = self.index(row, 0)
        self.dataChanged.emit(idx, idx, [int(PlaylistRoles.CHECKED)])
        self.selection_count_changed.emit(len(self._checked_rows), len(self._items))
        return True

    def select_all(self, rows: Iterable[int] | None = None) -> None:
        target_rows = list(range(len(self._items))) if rows is None else list(rows)
        changed = False
        for row in target_rows:
            if self.is_selectable(row) and row not in self._checked_rows:
                self._checked_rows.add(row)
                changed = True
        if changed and self._items:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._items) - 1, 0),
                [int(PlaylistRoles.CHECKED)],
            )
            self.selection_count_changed.emit(len(self._checked_rows), len(self._items))

    def deselect_all(self) -> None:
        if not self._checked_rows:
            return
        self._checked_rows.clear()
        if self._items:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._items) - 1, 0),
                [int(PlaylistRoles.CHECKED)],
            )
        self.selection_count_changed.emit(0, len(self._items))

    def select_new_only(self, rows: Iterable[int] | None = None) -> None:
        """Check only available items that are NEW or FILE_MISSING (skips downloaded/in-queue)."""
        target_set = set(range(len(self._items))) if rows is None else set(rows)
        new_checked: set[int] = set()
        for row in target_set:
            if not self.is_selectable(row):
                continue
            item = self._items[row]
            pre = self._prechecks.get(item.media_id)
            if pre is None or pre.state in (PrecheckState.NEW, PrecheckState.FILE_MISSING):
                new_checked.add(row)

        self._checked_rows = new_checked
        if self._items:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._items) - 1, 0),
                [int(PlaylistRoles.CHECKED)],
            )
        self.selection_count_changed.emit(len(self._checked_rows), len(self._items))

    def selected_items(self) -> list[PlaylistItem]:
        return [self._items[r] for r in sorted(self._checked_rows) if 0 <= r < len(self._items)]

    def selected_count(self) -> int:
        return len(self._checked_rows)


class PlaylistFilterProxyModel(QSortFilterProxyModel):
    """Fast proxy filtering PlaylistListModel by search query and precheck status."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._search_text = ""
        self._status_filter = "All"

    def _apply_filter_change(self, setter: object) -> None:
        if hasattr(self, "beginFilterChange") and hasattr(self, "endFilterChange"):
            self.beginFilterChange()
            if callable(setter):
                setter()
            self.endFilterChange()
        else:
            if callable(setter):
                setter()
            self.invalidateFilter()

    def set_search_text(self, text: str) -> None:
        norm = text.strip().lower()
        if norm != self._search_text:

            def _update() -> None:
                self._search_text = norm

            self._apply_filter_change(_update)

    def set_status_filter(self, mode: str) -> None:
        if mode != self._status_filter:

            def _update() -> None:
                self._status_filter = mode

            self._apply_filter_change(_update)

    def filterAcceptsRow(  # noqa: N802
        self,
        source_row: int,
        source_parent: ModelIndex,
    ) -> bool:
        model = self.sourceModel()
        if model is None:
            return True
        idx = model.index(source_row, 0, source_parent)
        item = model.data(idx, int(PlaylistRoles.ITEM))
        if not isinstance(item, PlaylistItem):
            return False

        if self._search_text and (
            self._search_text not in item.title.lower()
            and self._search_text not in item.uploader.lower()
        ):
            return False

        pre = model.data(idx, int(PlaylistRoles.PRECHECK))
        state = pre.state if isinstance(pre, PrecheckResult) else PrecheckState.NEW

        if self._status_filter == "New Only":
            return item.available and state in (PrecheckState.NEW, PrecheckState.FILE_MISSING)
        if self._status_filter == "Downloaded":
            return state == PrecheckState.ALREADY_DOWNLOADED
        if self._status_filter == "In Queue":
            return state == PrecheckState.ALREADY_IN_QUEUE
        return True

    def visible_source_rows(self) -> list[int]:
        return [self.mapToSource(self.index(r, 0)).row() for r in range(self.rowCount())]
