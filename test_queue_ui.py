import sys
from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout
from PySide6.QtCore import QTimer
from core.queue_item import QueueItem
from services.queue_manager import QueueManager
from ui.components.queue_widget import QueueWidget
import uuid

class MockMainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Queue UI Mock Test")
        self.resize(600, 500)
        
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)
        
        self.queue_manager = QueueManager()
        self.queue_widget = QueueWidget(self.queue_manager)
        layout.addWidget(self.queue_widget)
        
        # Populate dummy data
        states = [
            ("Waiting", "The First Song - Waiting", 0),
            ("Downloading", "The Second Song - Downloading", 45.2),
            ("Processing", "The Third Song - Processing", 100),
            ("Completed", "The Fourth Song - Completed", 100),
            ("Failed", "The Fifth Song - Failed", 0),
            ("Skipped", "The Sixth Song - Skipped", 100),
            ("Cancelled", "The Seventh Song - Cancelled", 15),
        ]
        
        for i, (state, title, progress) in enumerate(states):
            item = QueueItem(
                queue_id=str(uuid.uuid4()),
                playlist_index=i,
                media_id=f"id_{i}",
                title=title,
                source_url=f"http://test.com/v={i}",
                mode="Audio",
                format_id="bestaudio",
                audio_format="mp3"
            )
            item.status = state
            item.progress = progress
            if state == "Downloading":
                item.speed = "1.2 MiB/s"
                item.eta = "00:05"
                item.size = "5.0 MiB"
            if state == "Failed":
                item.error_message = "HTTP Error 403 Forbidden"
                item.error_detail = "Detailed traceback:\nline 1\nline 2\nFailed to extract signatures"
                item.attempt_count = 2
            # Add silently to not trigger events until all added
            self.queue_manager.queue.append(item)
            
        self.queue_manager.queue_updated.emit()
            
        # Simulate active downloading item updating
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.simulate_progress)
        self.timer.start(500)
        
    def simulate_progress(self):
        # Find downloading item
        for item in self.queue_manager.queue:
            if item.status == "Downloading":
                item.progress += 2.5
                if item.progress >= 100:
                    item.status = "Completed"
                    item.progress = 100
                self.queue_manager.item_updated.emit(item.queue_id)
                break

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MockMainWindow()
    window.show()
    sys.exit(app.exec())
