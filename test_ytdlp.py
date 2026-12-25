import sys
import os
from PySide6.QtWidgets import QApplication
from services.ytdlp_service import YTDLPService

app = QApplication(sys.argv)

def on_finished(media_info):
    print(f"SUCCESS: {media_info.title}")
    app.quit()
    
def on_error(msg, detail):
    print(f"ERROR: {msg}")
    print(f"DETAIL: {detail}")
    app.quit()

svc = YTDLPService('https://youtube.com/watch?v=1zORiYv3VmU')
svc.finished_signal.connect(on_finished)
svc.error_signal.connect(on_error)

print("Starting service...")
svc.start()

app.exec()
