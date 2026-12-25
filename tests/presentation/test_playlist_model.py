"""Tests for virtualized PlaylistListModel & PlaylistFilterProxyModel at 1,000+ items."""

from __future__ import annotations

import time
from typing import Any

import pytest

from mediaforge.domain.models import PlaylistItem, PrecheckResult, PrecheckState
from mediaforge.presentation.models import PlaylistFilterProxyModel, PlaylistListModel


@pytest.mark.ui
def test_playlist_model_handles_1000_items_filtering_and_selection(qtbot: Any) -> None:
    items: list[PlaylistItem] = []
    prechecks: dict[str, PrecheckResult] = {}

    for i in range(1, 1001):
        mid = f"vid_{i:04d}"
        available = i % 50 != 0  # 20 unavailable
        items.append(
            PlaylistItem(
                index=i,
                media_id=mid,
                title=f"Track {i:04d} - {'Special' if i % 10 == 0 else 'Normal'}",
                url=f"https://www.youtube.com/watch?v={mid}",
                duration=180 + (i % 60),
                uploader="Ado" if i % 2 == 0 else "ReoNa",
                available=available,
            )
        )
        if i <= 100:
            prechecks[mid] = PrecheckResult(PrecheckState.ALREADY_DOWNLOADED, mid, "Downloaded")
        elif i <= 150:
            prechecks[mid] = PrecheckResult(PrecheckState.ALREADY_IN_QUEUE, mid, "In Queue")
        elif i <= 160:
            prechecks[mid] = PrecheckResult(PrecheckState.FILE_MISSING, mid, "Missing")
        else:
            prechecks[mid] = PrecheckResult(PrecheckState.NEW, mid, "Ready")

    model = PlaylistListModel()
    proxy = PlaylistFilterProxyModel()
    proxy.setSourceModel(model)

    t0 = time.monotonic()
    model.load_items(items, prechecks)
    elapsed = time.monotonic() - t0
    assert elapsed < 0.5
    assert model.rowCount() == 1000

    # Auto-selection skips ALREADY_DOWNLOADED (1..100), ALREADY_IN_QUEUE (101..150), and unavailable
    selected_ids = {item.media_id for item in model.selected_items()}
    assert "vid_0001" not in selected_ids  # downloaded
    assert "vid_0105" not in selected_ids  # in queue
    assert "vid_0200" not in selected_ids  # unavailable (200 % 50 == 0)
    assert "vid_0155" in selected_ids  # missing -> auto-selected
    assert "vid_0161" in selected_ids  # new -> auto-selected

    # Status filter: Downloaded
    proxy.set_status_filter("Downloaded")
    assert proxy.rowCount() == 100

    # Status filter: In Queue
    proxy.set_status_filter("In Queue")
    assert proxy.rowCount() == 50

    # Search filter + New Only
    proxy.set_status_filter("New Only")
    proxy.set_search_text("Special")
    visible = proxy.visible_source_rows()
    assert len(visible) > 0
    assert all((r + 1) % 10 == 0 and (r + 1) > 150 and (r + 1) % 50 != 0 for r in visible)

    # Clear & select_new_only
    model.deselect_all()
    assert model.selected_count() == 0

    model.select_new_only(visible)
    assert model.selected_count() == len(visible)

    # Toggle row off & on
    first_row = visible[0]
    assert model.toggle_row(first_row) is True
    assert model.selected_count() == len(visible) - 1
