"""HiDPI QPainter delegate for Queue rows with deterministic inline action hit-testing."""

from __future__ import annotations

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
from PySide6.QtGui import QColor, QFont, QFontMetrics, QHelpEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolTip,
)

from mediaforge.domain.models import DownloadJob, DownloadStatus, MediaType
from mediaforge.presentation.models.queue_model import QueueRoles
from mediaforge.presentation.theme.icons import render_svg_pixmap
from mediaforge.presentation.theme.tokens import ThemeTokens

ModelIndex = QModelIndex | QPersistentModelIndex

_ACTION_ICON_MAP: dict[str, str] = {
    "start": "play",
    "pause": "pause",
    "resume": "play",
    "cancel": "stop",
    "retry": "retry",
    "open": "external_link",
    "reveal": "folder",
    "error": "alert",
    "remove": "trash",
}

_ACTION_TOOLTIP_MAP: dict[str, str] = {
    "start": "Start Now",
    "pause": "Pause",
    "resume": "Resume",
    "cancel": "Cancel Download",
    "retry": "Retry Download",
    "open": "Open File",
    "reveal": "Reveal in Folder",
    "error": "View Error Details",
    "remove": "Remove from Queue",
}


def _fmt_bytes(num: int | None) -> str:
    if not num or num <= 0:
        return ""
    val = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0:
            return f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.1f} TB"


def _fmt_speed(bps: float | None) -> str:
    if not bps or bps <= 0:
        return ""
    return f"{_fmt_bytes(int(bps))}/s"


def _fmt_eta(seconds: int | None) -> str:
    if seconds is None or seconds < 0:
        return ""
    mins, secs = divmod(seconds, 60)
    hrs, mins = divmod(mins, 60)
    if hrs > 0:
        return f"ETA {hrs}:{mins:02d}:{secs:02d}"
    return f"ETA {mins:02d}:{secs:02d}"


class QueueItemDelegate(QStyledItemDelegate):
    """Card-row delegate with shared `action_rects()` layout for pixel-accurate hover/clicks."""

    action_triggered = Signal(str, str)  # (job_id, action_name)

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
        height = max(88, fm.height() * 3 + 36)
        return QSize(option.rect.width(), height)

    @staticmethod
    def actions_for_job(job: DownloadJob) -> list[str]:
        """Return ordered inline action names for `job.status` (left to right)."""
        st = job.status
        if st in (DownloadStatus.DOWNLOADING, DownloadStatus.POST_PROCESSING):
            return ["pause", "cancel"]
        if st == DownloadStatus.QUEUED:
            return ["start", "pause", "remove"]
        if st == DownloadStatus.RETRYING:
            return ["error", "pause", "cancel", "remove"]
        if st == DownloadStatus.PAUSED:
            return ["resume", "cancel"]
        if st in (DownloadStatus.COMPLETED, DownloadStatus.SKIPPED):
            return ["open", "reveal", "remove"]
        if st == DownloadStatus.FAILED:
            return ["retry", "error", "remove"]
        return ["retry", "remove"]

    @classmethod
    def action_rects(cls, option: QStyleOptionViewItem, job: DownloadJob) -> dict[str, QRect]:
        """Deterministic hit-test rectangles shared identically by `paint()` and `editorEvent()`."""
        card = option.rect.adjusted(8, 4, -8, -4)
        actions = cls.actions_for_job(job)
        btn_size = 28
        gap = 6
        right = card.right() - 12
        top = card.top() + 10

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
        job = index.data(int(QueueRoles.JOB))
        if not isinstance(job, DownloadJob):
            return
        retry_info = index.data(int(QueueRoles.RETRY_INFO))
        t = self._tokens

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        card = option.rect.adjusted(8, 4, -8, -4)
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        is_hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        bg = QColor(t.bg_selected if is_selected else (t.bg_hover if is_hover else t.bg_surface))
        border = QColor(t.border_focus if is_selected else t.border_subtle)
        painter.setPen(QPen(border, 1.0))
        painter.setBrush(bg)
        painter.drawRoundedRect(card, 10, 10)

        # Left Media Type Icon Box
        icon_box = QRect(card.left() + 12, card.top() + 14, 34, 34)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.bg_elevated))
        painter.drawRoundedRect(icon_box, 8, 8)
        icon_name = "music" if job.config.media_type == MediaType.AUDIO else "video"
        dpr = painter.device().devicePixelRatioF() if painter.device() else 1.0
        icon_pm = render_svg_pixmap(icon_name, color=t.accent, size=18, dpr=dpr)
        painter.drawPixmap(icon_box.left() + 8, icon_box.top() + 8, icon_pm)

        # Inline Action Buttons with subtle rounded surfaces
        rects = self.action_rects(option, job)
        actions_left = min((r.left() for r in rects.values()), default=card.right() - 12)
        for action_name, rect in rects.items():
            hovered_btn = is_hover and rect.contains(self._hover_pos)
            if hovered_btn and action_name in ("cancel", "remove"):
                btn_bg = QColor(t.danger_subtle)
                btn_border = QColor(t.danger)
            elif hovered_btn and action_name == "error" and job.status == DownloadStatus.RETRYING:
                btn_bg = QColor(t.warning_subtle)
                btn_border = QColor(t.warning)
            elif hovered_btn and action_name == "error":
                btn_bg = QColor(t.danger_subtle)
                btn_border = QColor(t.danger)
            elif hovered_btn and action_name in ("start", "resume"):
                btn_bg = QColor(t.accent_subtle)
                btn_border = QColor(t.accent)
            elif hovered_btn:
                btn_bg = QColor(t.bg_hover)
                btn_border = QColor(t.border_focus)
            else:
                btn_bg = QColor(t.bg_elevated)
                btn_border = QColor(t.border_subtle)

            painter.setPen(QPen(btn_border, 1.0))
            painter.setBrush(btn_bg)
            painter.drawRoundedRect(rect, 6, 6)

            if action_name == "error" and job.status == DownloadStatus.RETRYING:
                icon_color = t.warning
            elif action_name in ("error", "cancel") or (hovered_btn and action_name == "remove"):
                icon_color = t.danger
            elif action_name in ("start", "resume") or hovered_btn:
                icon_color = t.accent
            else:
                icon_color = t.text_secondary
            pm = render_svg_pixmap(
                _ACTION_ICON_MAP[action_name], color=icon_color, size=14, dpr=dpr
            )
            painter.drawPixmap(rect.left() + 7, rect.top() + 7, pm)

        # Status Pill (left of action buttons)
        pill_text, pill_bg, pill_fg = self._status_pill(job, retry_info)
        pill_font = QFont(option.font)
        pill_font.setPointSize(max(8, pill_font.pointSize() - 1))
        pill_font.setWeight(QFont.Weight.DemiBold)
        pill_fm = QFontMetrics(pill_font)
        pill_w = pill_fm.horizontalAdvance(pill_text) + 16
        pill_h = pill_fm.height() + 6
        pill_rect = QRect(actions_left - pill_w - 10, card.top() + 12, pill_w, pill_h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(pill_bg))
        painter.drawRoundedRect(pill_rect, pill_h // 2, pill_h // 2)
        painter.setFont(pill_font)
        painter.setPen(QColor(pill_fg))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, pill_text)

        # Title + Profile Subtitle
        text_left = icon_box.right() + 12
        title_w = max(60, pill_rect.left() - text_left - 12)

        title_font = QFont(option.font)
        title_font.setWeight(QFont.Weight.DemiBold)
        title_fm = QFontMetrics(title_font)
        idx_prefix = f"{job.playlist_index:03d} · " if job.playlist_index > 0 else ""
        elided_title = title_fm.elidedText(
            f"{idx_prefix}{job.title}", Qt.TextElideMode.ElideRight, title_w
        )
        painter.setFont(title_font)
        painter.setPen(QColor(t.text_primary))
        painter.drawText(
            QRect(text_left, card.top() + 10, title_w, title_fm.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided_title,
        )

        sub_font = QFont(option.font)
        sub_font.setPointSize(max(8, sub_font.pointSize() - 1))
        sub_fm = QFontMetrics(sub_font)
        fmt_tag = (
            job.config.audio_format.upper()
            if job.config.media_type == MediaType.AUDIO
            else job.config.video_container.upper()
        )
        sub_parts = [job.config.profile_name, f"{job.config.media_type.value} • {fmt_tag}"]
        if job.status == DownloadStatus.FAILED and job.error_message:
            sub_parts.append(job.error_message)
        sub_w = max(60, card.right() - text_left - 14)
        elided_sub = sub_fm.elidedText("  •  ".join(sub_parts), Qt.TextElideMode.ElideRight, sub_w)
        painter.setFont(sub_font)
        painter.setPen(
            QColor(t.danger if job.status == DownloadStatus.FAILED else t.text_secondary)
        )
        painter.drawText(
            QRect(text_left, card.top() + 12 + title_fm.height(), sub_w, sub_fm.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided_sub,
        )

        # Progress Bar + Concise Right-Aligned Status Subtext
        bar_y = card.bottom() - 18
        stats_text = self._stats_text(job, retry_info)
        stats_w = sub_fm.horizontalAdvance(stats_text) + 4 if stats_text else 0
        bar_right = card.right() - 14 - (stats_w + 12 if stats_w else 0)
        bar_rect = QRect(text_left, bar_y + 4, max(40, bar_right - text_left), 6)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.bg_elevated))
        painter.drawRoundedRect(bar_rect, 3, 3)

        pct = (
            100.0
            if job.status in (DownloadStatus.COMPLETED, DownloadStatus.SKIPPED)
            else job.progress.percent
        )
        pct = max(0.0, min(100.0, pct))
        fill_w = int(bar_rect.width() * (pct / 100.0))
        if fill_w > 0:
            painter.setBrush(QColor(self._bar_color(job)))
            painter.drawRoundedRect(QRect(bar_rect.left(), bar_rect.top(), fill_w, 6), 3, 3)

        if stats_text:
            painter.setFont(sub_font)
            stats_color = t.warning if job.status == DownloadStatus.RETRYING else t.text_muted
            painter.setPen(QColor(stats_color))
            painter.drawText(
                QRect(bar_rect.right() + 12, bar_y - 2, stats_w, sub_fm.height() + 4),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                stats_text,
            )

        painter.restore()

    def helpEvent(  # noqa: N802
        self,
        event: QHelpEvent,
        view: QAbstractItemView,
        option: QStyleOptionViewItem,
        index: ModelIndex,
    ) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            job = index.data(int(QueueRoles.JOB))
            if isinstance(job, DownloadJob):
                for action_name, rect in self.action_rects(option, job).items():
                    if rect.contains(event.pos()):
                        QToolTip.showText(event.globalPos(), _ACTION_TOOLTIP_MAP[action_name], view)
                        return True
        QToolTip.hideText()
        return super().helpEvent(event, view, option, index)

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
                job = index.data(int(QueueRoles.JOB))
                if isinstance(job, DownloadJob):
                    for action_name, rect in self.action_rects(option, job).items():
                        if rect.contains(pos):
                            self.action_triggered.emit(job.job_id, action_name)
                            return True
        return super().editorEvent(event, model, option, index)

    def _status_pill(self, job: DownloadJob, retry_info: object) -> tuple[str, str, str]:
        t = self._tokens
        st = job.status
        if st == DownloadStatus.DOWNLOADING:
            return ("Downloading", t.accent_subtle, t.accent)
        if st == DownloadStatus.POST_PROCESSING:
            return ("Processing", t.info_subtle, t.info)
        if st == DownloadStatus.RETRYING:
            if isinstance(retry_info, tuple) and len(retry_info) == 3:
                _att, _max, rem = retry_info
                return (f"Retrying ({max(1, int(rem))}s)", t.warning_subtle, t.warning)
            return ("Retrying", t.warning_subtle, t.warning)
        if st == DownloadStatus.PAUSED:
            return ("Paused", t.muted_badge, t.paused)
        if st == DownloadStatus.COMPLETED:
            return ("Completed", t.success_subtle, t.success)
        if st == DownloadStatus.SKIPPED:
            return ("Skipped", t.warning_subtle, t.warning)
        if st == DownloadStatus.FAILED:
            return ("Failed", t.danger_subtle, t.danger)
        if st == DownloadStatus.CANCELLED:
            return ("Cancelled", t.muted_badge, t.text_muted)
        return ("Queued", t.muted_badge, t.text_secondary)

    def _bar_color(self, job: DownloadJob) -> str:
        t = self._tokens
        if job.status in (DownloadStatus.COMPLETED, DownloadStatus.SKIPPED):
            return t.success
        if job.status == DownloadStatus.FAILED:
            return t.danger
        if job.status == DownloadStatus.PAUSED:
            return t.paused
        if job.status == DownloadStatus.RETRYING:
            return t.warning
        return t.accent

    @staticmethod
    def _stats_text(job: DownloadJob, retry_info: object) -> str:
        st = job.status
        if st == DownloadStatus.QUEUED:
            return "Queued · Ready"
        if st == DownloadStatus.PAUSED:
            return "Paused · Resumable"
        if st == DownloadStatus.RETRYING:
            if isinstance(retry_info, tuple) and len(retry_info) == 3:
                _att, _max, rem = retry_info
                base = f"Retrying in {max(1, int(rem))}s"
            else:
                base = "Retrying"
            if job.error_message:
                return f"{base} · {job.error_message}"
            return f"{base}..."
        if st in (DownloadStatus.COMPLETED, DownloadStatus.SKIPPED):
            return _fmt_bytes(job.file_size) or "100%"
        if st == DownloadStatus.POST_PROCESSING:
            return "Finalizing media..."
        if st == DownloadStatus.DOWNLOADING:
            p = job.progress
            parts: list[str] = []
            dl_str = _fmt_bytes(p.downloaded_bytes)
            tot_str = _fmt_bytes(p.total_bytes)
            if dl_str and tot_str:
                parts.append(f"{dl_str} / {tot_str}")
            else:
                parts.append(f"{p.percent:.1f}%")
            spd = _fmt_speed(p.speed_bps)
            if spd:
                parts.append(spd)
            eta = _fmt_eta(p.eta_seconds)
            if eta:
                parts.append(eta)
            return " · ".join(parts)
        return ""
