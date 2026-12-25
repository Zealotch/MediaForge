"""Grid card QStyledItemDelegate for LibraryView with rounded 16:9 cover art & SVG fallback."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from mediaforge.domain.models import DownloadJob, FileStatus, MediaType
from mediaforge.presentation.models.library_model import LibraryRoles
from mediaforge.presentation.theme.icons import render_svg_pixmap
from mediaforge.presentation.theme.tokens import ThemeTokens

ModelIndex = QModelIndex | QPersistentModelIndex


def _fmt_size(num: int) -> str:
    if num <= 0:
        return "Unknown"
    val = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0:
            return f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.1f} TB"


class LibraryCardDelegate(QStyledItemDelegate):
    """Renders crisp 16:9 media cards with async cover art and themed SVG fallbacks."""

    CARD_WIDTH = 224
    CARD_HEIGHT = 226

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
        return QSize(self.CARD_WIDTH, self.CARD_HEIGHT)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: ModelIndex,
    ) -> None:
        job = index.data(int(LibraryRoles.JOB))
        if not isinstance(job, DownloadJob):
            return
        thumb = index.data(int(LibraryRoles.THUMBNAIL))
        t = self._tokens

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        card = option.rect.adjusted(6, 6, -6, -6)
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        is_hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

        bg = QColor(t.bg_selected if is_selected else (t.bg_hover if is_hover else t.bg_surface))
        border = QColor(
            t.accent if is_selected else (t.border_default if is_hover else t.border_subtle)
        )
        painter.setPen(QPen(border, 1.2 if is_selected else 1.0))
        painter.setBrush(bg)
        painter.drawRoundedRect(card, 10, 10)

        # 16:9 Cover Area
        cover_w = card.width() - 16
        cover_h = int(cover_w * 9 / 16)
        cover_rect = QRect(card.left() + 8, card.top() + 8, cover_w, cover_h)

        clip = QPainterPath()
        clip.addRoundedRect(QRectF(cover_rect), 7.0, 7.0)
        painter.save()
        painter.setClipPath(clip)
        painter.fillRect(cover_rect, QColor(t.bg_elevated))

        dpr = painter.device().devicePixelRatioF() if painter.device() else 1.0
        if isinstance(thumb, QPixmap) and not thumb.isNull():
            scaled = thumb.scaled(
                cover_rect.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = max(0, (scaled.width() - cover_rect.width()) // 2)
            sy = max(0, (scaled.height() - cover_rect.height()) // 2)
            painter.drawPixmap(
                cover_rect, scaled, QRect(sx, sy, cover_rect.width(), cover_rect.height())
            )
        else:
            icon_name = "music" if job.config.media_type == MediaType.AUDIO else "video"
            pm = render_svg_pixmap(icon_name, color=t.text_muted, size=34, dpr=dpr)
            painter.drawPixmap(
                cover_rect.center().x() - 17,
                cover_rect.center().y() - 17,
                pm,
            )
        painter.restore()

        # Media Type Badge (top-left over cover)
        badge_font = QFont(option.font)
        badge_font.setPointSize(max(7, badge_font.pointSize() - 2))
        badge_font.setWeight(QFont.Weight.DemiBold)
        badge_fm = QFontMetrics(badge_font)
        type_label = "AUDIO" if job.config.media_type == MediaType.AUDIO else "VIDEO"
        bw = badge_fm.horizontalAdvance(type_label) + 12
        bh = badge_fm.height() + 4
        b_rect = QRect(cover_rect.left() + 6, cover_rect.top() + 6, bw, bh)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 175))
        painter.drawRoundedRect(b_rect, 4, 4)
        painter.setFont(badge_font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(b_rect, Qt.AlignmentFlag.AlignCenter, type_label)

        # Missing File Warning Badge (top-right over cover)
        if job.file_status == FileStatus.MISSING:
            mw = badge_fm.horizontalAdvance("MISSING") + 12
            m_rect = QRect(cover_rect.right() - mw - 6, cover_rect.top() + 6, mw, bh)
            painter.setBrush(QColor(t.danger))
            painter.drawRoundedRect(m_rect, 4, 4)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(m_rect, Qt.AlignmentFlag.AlignCenter, "MISSING")

        # Title (2 lines max, word-wrapped)
        title_font = QFont(option.font)
        title_font.setWeight(QFont.Weight.DemiBold)
        title_fm = QFontMetrics(title_font)
        title_rect = QRect(
            card.left() + 10,
            cover_rect.bottom() + 8,
            card.width() - 20,
            title_fm.height() * 2 + 4,
        )
        painter.setFont(title_font)
        painter.setPen(QColor(t.text_primary))
        painter.drawText(
            title_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            job.title,
        )

        # Footer: Artist/Uploader + Format/Size
        sub_font = QFont(option.font)
        sub_font.setPointSize(max(8, sub_font.pointSize() - 1))
        sub_fm = QFontMetrics(sub_font)
        artist = job.artist or job.uploader or job.channel or "Unknown"
        fmt = (
            job.config.audio_format.upper()
            if job.config.media_type == MediaType.AUDIO and job.config.audio_format
            else job.config.video_container.upper()
        )
        footer = f"{artist}  •  {fmt}  •  {_fmt_size(job.file_size)}"
        elided_footer = sub_fm.elidedText(footer, Qt.TextElideMode.ElideRight, card.width() - 20)
        footer_rect = QRect(
            card.left() + 10,
            card.bottom() - sub_fm.height() - 10,
            card.width() - 20,
            sub_fm.height() + 2,
        )
        painter.setFont(sub_font)
        painter.setPen(QColor(t.text_secondary))
        painter.drawText(
            footer_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided_footer,
        )

        painter.restore()
