"""HiDPI QPainter delegate for History rows with hit-tested inline actions."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import (
    QAbstractItemModel,
    QEvent,
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QRect,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from mediaforge.domain.models import DownloadJob, DownloadStatus, FileStatus, MediaType
from mediaforge.presentation.models.history_model import HistoryRoles
from mediaforge.presentation.theme.icons import render_svg_pixmap
from mediaforge.presentation.theme.tokens import ThemeTokens

ModelIndex = QModelIndex | QPersistentModelIndex

_HISTORY_ACTION_ICONS: dict[str, str] = {
    "open": "external_link",
    "reveal": "folder",
    "retry": "retry",
    "error": "alert",
    "remove": "trash",
}


def _fmt_date(iso: str) -> str:
    if not iso:
        return ""
    try:
        return datetime.fromisoformat(iso).strftime("%d %b %Y %H:%M")
    except ValueError:
        return iso[:16]


def _fmt_size(num: int) -> str:
    if num <= 0:
        return "Unknown"
    val = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0:
            return f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.1f} TB"


class HistoryItemDelegate(QStyledItemDelegate):
    """Renders History records with deterministic inline action buttons."""

    action_triggered = Signal(str, str)  # (job_id, action)

    def __init__(self, tokens: ThemeTokens, parent=None) -> None:  # type: ignore[no-untyped-def]
        super().__init__(parent)
        self._tokens = tokens
        self._hover_pos = QPoint(-1, -1)

    def set_tokens(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens

    def sizeHint(  # noqa: N802
        self,
        option: QStyleOptionViewItem,
        index: ModelIndex,
    ) -> QSize:
        fm = QFontMetrics(option.font)
        return QSize(option.rect.width(), max(68, fm.height() * 2 + 28))

    @staticmethod
    def actions_for_job(job: DownloadJob) -> list[str]:
        if job.status in (DownloadStatus.COMPLETED, DownloadStatus.SKIPPED):
            if job.file_status == FileStatus.MISSING:
                return ["retry", "remove"]
            return ["open", "reveal", "remove"]
        if job.status == DownloadStatus.FAILED:
            return ["retry", "error", "remove"]
        return ["retry", "remove"]

    @classmethod
    def action_rects(cls, option: QStyleOptionViewItem, job: DownloadJob) -> dict[str, QRect]:
        card = option.rect.adjusted(8, 3, -8, -3)
        actions = cls.actions_for_job(job)
        btn_size = 28
        gap = 6
        right = card.right() - 12
        top = card.top() + (card.height() - btn_size) // 2

        rects: dict[str, QRect] = {}
        for action in reversed(actions):
            left = right - btn_size
            rects[action] = QRect(left, top, btn_size, btn_size)
            right = left - gap
        return rects

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: ModelIndex,
    ) -> None:
        job = index.data(int(HistoryRoles.JOB))
        if not isinstance(job, DownloadJob):
            return
        t = self._tokens

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        card = option.rect.adjusted(8, 3, -8, -3)
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        is_hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        bg = QColor(t.bg_selected if is_selected else (t.bg_hover if is_hover else t.bg_surface))
        painter.setPen(QPen(QColor(t.border_subtle), 1.0))
        painter.setBrush(bg)
        painter.drawRoundedRect(card, 9, 9)

        dpr = painter.device().devicePixelRatioF() if painter.device() else 1.0

        # Inline Action Buttons
        rects = self.action_rects(option, job)
        actions_left = min((r.left() for r in rects.values()), default=card.right() - 12)
        for action_name, rect in rects.items():
            hovered = is_hover and rect.contains(self._hover_pos)
            if hovered:
                painter.setPen(QPen(QColor(t.border_default), 1.0))
                painter.setBrush(QColor(t.bg_elevated))
                painter.drawRoundedRect(rect, 6, 6)
            color = (
                t.danger if action_name == "error" else (t.accent if hovered else t.text_secondary)
            )
            pm = render_svg_pixmap(
                _HISTORY_ACTION_ICONS[action_name], color=color, size=15, dpr=dpr
            )
            painter.drawPixmap(rect.left() + 6, rect.top() + 6, pm)

        # Status Pill
        pill_text, pill_bg, pill_fg = self._pill_for_job(job)
        pill_font = QFont(option.font)
        pill_font.setPointSize(max(8, pill_font.pointSize() - 1))
        pill_font.setWeight(QFont.Weight.DemiBold)
        pill_fm = QFontMetrics(pill_font)
        pw = pill_fm.horizontalAdvance(pill_text) + 16
        ph = pill_fm.height() + 6
        pill_rect = QRect(actions_left - pw - 10, card.top() + (card.height() - ph) // 2, pw, ph)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(pill_bg))
        painter.drawRoundedRect(pill_rect, ph // 2, ph // 2)
        painter.setFont(pill_font)
        painter.setPen(QColor(pill_fg))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, pill_text)

        # Title + Subtitle
        text_left = card.left() + 14
        text_w = max(60, pill_rect.left() - text_left - 12)

        title_font = QFont(option.font)
        title_font.setWeight(QFont.Weight.DemiBold)
        title_fm = QFontMetrics(title_font)

        sub_font = QFont(option.font)
        sub_font.setPointSize(max(8, sub_font.pointSize() - 1))
        sub_fm = QFontMetrics(sub_font)

        fmt = (
            job.config.audio_format.upper()
            if job.config.media_type == MediaType.AUDIO and job.config.audio_format
            else job.config.video_container.upper()
        )
        meta_parts = [
            job.artist or job.uploader or "Unknown",
            f"{job.config.media_type.value} • {fmt}",
            _fmt_size(job.file_size),
            _fmt_date(job.completed_at or job.created_at),
        ]
        if job.status == DownloadStatus.FAILED and job.error_message:
            meta_parts.append(job.error_message)
        sub_text = "  •  ".join(p for p in meta_parts if p)

        total_h = title_fm.height() + sub_fm.height() + 3
        top_y = card.top() + (card.height() - total_h) // 2

        painter.setFont(title_font)
        painter.setPen(QColor(t.text_primary))
        painter.drawText(
            QRect(text_left, top_y, text_w, title_fm.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            title_fm.elidedText(job.title, Qt.TextElideMode.ElideRight, text_w),
        )

        painter.setFont(sub_font)
        painter.setPen(
            QColor(t.danger if job.status == DownloadStatus.FAILED else t.text_secondary)
        )
        painter.drawText(
            QRect(text_left, top_y + title_fm.height() + 3, text_w, sub_fm.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            sub_fm.elidedText(sub_text, Qt.TextElideMode.ElideRight, text_w),
        )

        painter.restore()

    def editorEvent(  # noqa: N802
        self,
        event: QEvent,
        model: QAbstractItemModel,
        option: QStyleOptionViewItem,
        index: ModelIndex,
    ) -> bool:
        if isinstance(event, QMouseEvent):
            pos = event.position().toPoint()
            if event.type() == QEvent.Type.MouseMove:
                self._hover_pos = pos
                return False
            if (
                event.type() == QEvent.Type.MouseButtonRelease
                and event.button() == Qt.MouseButton.LeftButton
            ):
                job = index.data(int(HistoryRoles.JOB))
                if isinstance(job, DownloadJob):
                    for action_name, rect in self.action_rects(option, job).items():
                        if rect.contains(pos):
                            self.action_triggered.emit(job.job_id, action_name)
                            return True
        return super().editorEvent(event, model, option, index)

    def _pill_for_job(self, job: DownloadJob) -> tuple[str, str, str]:
        t = self._tokens
        if job.status == DownloadStatus.COMPLETED:
            if job.file_status == FileStatus.MISSING:
                return ("Missing", t.warning_subtle, t.warning)
            return ("Completed", t.success_subtle, t.success)
        if job.status == DownloadStatus.SKIPPED:
            return ("Skipped", t.warning_subtle, t.warning)
        if job.status == DownloadStatus.FAILED:
            return ("Failed", t.danger_subtle, t.danger)
        return ("Cancelled", t.muted_badge, t.text_muted)
