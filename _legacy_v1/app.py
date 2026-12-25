import sys
import os

# Add project root to sys.path so modules can be imported
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon
from PySide6.QtCore import Qt
from utils.logger import setup_logger
from database.db import init_db
from ui.main_window import MainWindow

def set_windows_app_user_model_id():
    # Make sure Windows groups the app properly in the taskbar and uses the correct icon
    if sys.platform == "win32":
        import ctypes
        myappid = 'mycompany.mediaforge.v0.1' # arbitrary string
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
        except Exception:
            pass

def main():
    logger = setup_logger()
    logger.info("Initializing MediaForge")
    
    set_windows_app_user_model_id()
    app = QApplication(sys.argv)
    
    # Set Application Icon
    if getattr(sys, 'frozen', False):
        base_path = sys._MEIPASS
    else:
        base_path = os.path.dirname(os.path.abspath(__file__))
        
    icon_path = os.path.join(base_path, "resources", "icons", "app_icon.ico")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    
    # Set a simple dark theme stylesheet
    app.setStyleSheet("""
        QMainWindow, QDialog, QWidget {
            background-color: #1e1e1e;
            color: #ffffff;
        }
        QLineEdit {
            background-color: #2d2d2d;
            border: 1px solid #3d3d3d;
            padding: 5px;
            color: #ffffff;
        }
        QPushButton {
            background-color: #3d3d3d;
            border: 1px solid #4d4d4d;
            padding: 5px 15px;
            color: #ffffff;
            border-radius: 3px;
        }
        QPushButton:hover {
            background-color: #4d4d4d;
        }
        QPushButton:pressed {
            background-color: #2d2d2d;
        }
        QPushButton:disabled {
            background-color: #2a2a2a;
            color: #666666;
            border: 1px solid #333333;
        }
        QTabWidget::pane {
            border: 1px solid #3d3d3d;
        }
        QTabBar::tab {
            background-color: #2d2d2d;
            padding: 8px 15px;
            border: 1px solid #3d3d3d;
        }
        QTabBar::tab:selected {
            background-color: #3d3d3d;
        }
    """)
    
    from database.db import init_db
    try:
        init_db()
    except Exception as e:
        print(f"Failed to initialize database: {e}")
        
    window = MainWindow()
    window.show()
    
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
