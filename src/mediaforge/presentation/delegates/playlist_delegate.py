"""Custom HiDPI QStyledItemDelegate rendering virtualized playlist rows at 60 FPS."""

from __future__ import annotations

from PySide6.QtCore import (
    QAbstractItemModel,
    QEvent,
    QModelIndex,
    QPersistentModelIndex,
    QRect,
    QSize,
    Qt,
)
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from mediaforge.domain.models import PlaylistItem, PrecheckResult, PrecheckState
from mediaforge.presentation.models.playlist_model import (
    PlaylistFilterProxyModel,
    PlaylistListModel,
    PlaylistRoles,
)
from mediaforge.presentation.theme.tokens import ThemeTokens

ModelIndex = QModelIndex | QPersistentModelIndex


class PlaylistItemDelegate(QStyledItemDelegate):
    """High-DPI QPainter delegate for playlist rows with checkbox, index, title, and status."""

    def __init__(self, tokens: ThemeTokens, parent=None) -> None:  # type: ignore[no-untyped-def]
        super().__init__(parent)
        self._tokens = tokens

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens

    def sizeHint(  # noqa: N802
        self,
        option: QStyleOptionViewItem,
        index: ModelIndex,
    ) -> QSize:
        fm = QFontMetrics(option.font)
        height = max(58, fm.height() * 2 + 26)
        return QSize(option.rect.width(), height)

    def _checkbox_rect(self, rect: QRect) -> QRect:
        box_size = 18
        x = rect.left() + 14
        y = rect.top() + (rect.height() - box_size) // 2
        return QRect(x, y, box_size, box_size)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: ModelIndex,
    ) -> None:
        item = index.data(int(PlaylistRoles.ITEM))
        if not isinstance(item, PlaylistItem):
            return
        pre = index.data(int(PlaylistRoles.PRECHECK))
        checked = bool(index.data(int(PlaylistRoles.CHECKED)))
        t = self._tokens

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = option.rect.adjusted(6, 3, -6, -3)
        is_hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)

        # Row background
        if is_selected:
            bg = QColor(t.bg_selected)
            border_color = QColor(t.border_default)
        elif is_hover:
            bg = QColor(t.bg_hover)
            border_color = QColor(t.border_default)
        else:
            bg = QColor(t.bg_surface)
            border_color = QColor(t.border_subtle)

        painter.setPen(QPen(border_color, 1.0))
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, 8, 8)

        # Checkbox
        cb_rect = self._checkbox_rect(rect)
        if not item.available:
            painter.setPen(QPen(QColor(t.border_subtle), 1.0))
            painter.setBrush(QColor(t.bg_canvas))
            painter.drawRoundedRect(cb_rect, 4, 4)
        elif checked:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.accent))
            painter.drawRoundedRect(cb_rect, 4, 4)
            # Crisp checkmark
            pen = QPen(QColor(t.text_on_accent), 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            cx, cy = cb_rect.left(), cb_rect.top()
            painter.drawLine(cx + 4, cy + 9, cx + 7, cy + 13)
            painter.drawLine(cx + 7, cy + 13, cx + 14, cy + 5)
        else:
            painter.setPen(QPen(QColor(t.border_default), 1.25))
            painter.setBrush(QColor(t.bg_input))
            painter.drawRoundedRect(cb_rect, 4, 4)

        # Track Index (tabular monospace right-aligned: 001 .. 1194)
        idx_font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        idx_font.setPixelSize(11)
        painter.setFont(idx_font)
        painter.setPen(QColor(t.text_muted))
        idx_rect = QRect(cb_rect.right() + 10, rect.top(), 38, rect.height())
        painter.drawText(
            idx_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            f"{item.index:03d}",
        )

        # Precheck Pill (right-aligned)
        pill_text, pill_bg, pill_fg = self._pill_style(item, pre)
        pill_font = QFont(option.font)
        pill_font.setPointSize(max(8, pill_font.pointSize() - 1))
        pill_font.setWeight(QFont.Weight.DemiBold)
        pill_fm = QFontMetrics(pill_font)
        pill_w = pill_fm.horizontalAdvance(pill_text) + 18
        pill_h = pill_fm.height() + 6
        pill_rect = QRect(
            rect.right() - pill_w - 12,
            rect.top() + (rect.height() - pill_h) // 2,
            pill_w,
            pill_h,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(pill_bg))
        painter.drawRoundedRect(pill_rect, pill_h // 2, pill_h // 2)
        painter.setFont(pill_font)
        painter.setPen(QColor(pill_fg))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, pill_text)

        # Title + Subtitle
        text_left = idx_rect.right() + 12
        text_width = max(40, pill_rect.left() - text_left - 12)

        title_font = QFont(option.font)
        title_font.setPixelSize(13)
        title_font.setWeight(QFont.Weight.Medium)
        title_fm = QFontMetrics(title_font)
        title_color = QColor(t.text_primary if item.available else t.text_muted)
        elided_title = title_fm.elidedText(item.title, Qt.TextElideMode.ElideRight, text_width)

        sub_font = QFont(option.font)
        sub_font.setPixelSize(11)
        sub_fm = QFontMetrics(sub_font)
        subtitle_parts = [p for p in (item.uploader or item.channel, item.formatted_duration) if p]
        subtitle = "  •  ".join(subtitle_parts) or "Unknown duration"
        elided_sub = sub_fm.elidedText(subtitle, Qt.TextElideMode.ElideRight, text_width)

        gap = 5
        total_text_h = title_fm.height() + sub_fm.height() + gap
        top_y = rect.top() + (rect.height() - total_text_h) // 2

        painter.setFont(title_font)
        painter.setPen(title_color)
        painter.drawText(
            QRect(text_left, top_y, text_width, title_fm.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided_title,
        )

        painter.setFont(sub_font)
        painter.setPen(QColor(t.text_secondary))
        painter.drawText(
            QRect(text_left, top_y + title_fm.height() + gap, text_width, sub_fm.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided_sub,
        )

        painter.restore()

    def editorEvent(  # noqa: N802
        self,
        event: QEvent,
        model: QAbstractItemModel,
        option: QStyleOptionViewItem,
        index: ModelIndex,
    ) -> bool:
        if (
            event.type() == QEvent.Type.MouseButtonRelease
            and isinstance(event, QMouseEvent)
            and event.button() == Qt.MouseButton.LeftButton
        ):
            # Toggle on click anywhere on the row for fast playlist curation
            if isinstance(model, PlaylistFilterProxyModel):
                src_idx = model.mapToSource(index)
                src_model = model.sourceModel()
                if isinstance(src_model, PlaylistListModel):
                    src_model.toggle_row(src_idx.row())
                    return True
            elif isinstance(model, PlaylistListModel):
                model.toggle_row(index.row())
                return True
        return super().editorEvent(event, model, option, index)

    def _pill_style(
        self,
        item: PlaylistItem,
        pre: object,
    ) -> tuple[str, str, str]:
        t = self._tokens
        if not item.available:
            return ("Unavailable", t.danger_subtle, t.danger)
        if isinstance(pre, PrecheckResult):
            if pre.state == PrecheckState.ALREADY_DOWNLOADED:
                return ("Downloaded", t.success_subtle, t.success)
            if pre.state == PrecheckState.ALREADY_IN_QUEUE:
                return ("In Queue", t.info_subtle, t.info)
            if pre.state == PrecheckState.FILE_MISSING:
                return ("Missing", t.warning_subtle, t.warning)
        return ("New", t.accent_subtle, t.accent)
