from PySide6.QtWidgets import QWidget, QLabel, QHBoxLayout, QVBoxLayout, QGraphicsOpacityEffect, QApplication
from PySide6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QColor, QPalette

class ToastNotification(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(15, 10, 15, 10)
        
        self.bg_widget = QWidget(self)
        self.bg_widget.setStyleSheet("""
            QWidget {
                background-color: #333333;
                border-radius: 8px;
                border: 1px solid #555555;
            }
        """)
        
        self.bg_layout = QHBoxLayout(self.bg_widget)
        self.bg_layout.setContentsMargins(15, 10, 15, 10)
        
        self.lbl_icon = QLabel()
        self.lbl_icon.setStyleSheet("font-size: 16px; border: none; background: transparent;")
        
        self.lbl_message = QLabel()
        self.lbl_message.setStyleSheet("color: white; font-weight: bold; border: none; background: transparent;")
        
        self.bg_layout.addWidget(self.lbl_icon)
        self.bg_layout.addWidget(self.lbl_message)
        
        self.layout.addWidget(self.bg_widget)
        
        self.opacity_effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.opacity_effect)
        
        self.animation = QPropertyAnimation(self.opacity_effect, b"opacity")
        self.animation.setEasingCurve(QEasingCurve.InOutQuad)
        
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide_toast)
        
        self.hide()

    def show_message(self, message: str, level: str = "INFO", duration: int = 3000):
        self.lbl_message.setText(message)
        
        if level == "INFO":
            self.lbl_icon.setText("ℹ️")
            self.bg_widget.setStyleSheet("QWidget { background-color: #2b2b2b; border-radius: 8px; border: 1px solid #444444; }")
        elif level == "SUCCESS":
            self.lbl_icon.setText("✅")
            self.bg_widget.setStyleSheet("QWidget { background-color: #1e3b22; border-radius: 8px; border: 1px solid #2e5c35; }")
        elif level == "WARNING":
            self.lbl_icon.setText("⚠️")
            self.bg_widget.setStyleSheet("QWidget { background-color: #4a3c10; border-radius: 8px; border: 1px solid #735c18; }")
        elif level == "ERROR":
            self.lbl_icon.setText("❌")
            self.bg_widget.setStyleSheet("QWidget { background-color: #4a1c1c; border-radius: 8px; border: 1px solid #732a2a; }")

        self.adjustSize()
        
        # Position at bottom center of parent or screen
        if self.parent():
            parent_rect = self.parent().geometry()
            x = parent_rect.x() + (parent_rect.width() - self.width()) // 2
            y = parent_rect.y() + parent_rect.height() - self.height() - 40
            self.move(x, y)
        
        self.setWindowOpacity(1.0)
        self.opacity_effect.setOpacity(0.0)
        self.show()
        
        self.animation.stop()
        self.animation.setDuration(300)
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.start()
        
        self.timer.start(duration)

    def hide_toast(self):
        self.animation.stop()
        self.animation.setDuration(300)
        self.animation.setStartValue(1.0)
        self.animation.setEndValue(0.0)
        self.animation.finished.connect(self.hide)
        self.animation.start()
