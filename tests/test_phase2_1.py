import unittest
from unittest.mock import patch, MagicMock
from core.media_info import MediaInfo, FormatInfo, PlaylistMetadata
from services.ytdlp_service import YTDLPService
from ui.format_selector import FormatSelector
from PySide6.QtWidgets import QApplication
import sys

# Ensure QApplication exists for widgets
app = QApplication.instance()
if not app:
    app = QApplication(sys.argv)

class TestPhase2_1(unittest.TestCase):
    def setUp(self):
        self.selector = FormatSelector()

    def test_single_video_heuristics(self):
        f1 = FormatInfo("1", "mp4", "1920x1080", 60.0, "avc1", "none", 4000.0, 1000, "", "video_only")
        f2 = FormatInfo("2", "mp4", "1920x1080", 30.0, "avc1", "none", 3000.0, 800, "", "video_only")
        f3 = FormatInfo("3", "webm", "1920x1080", 60.0, "vp9", "none", 4000.0, 900, "", "video_only")
        
        m = MediaInfo(id="v1", title="V1", url="", uploader="", channel="", duration=10, 
                      thumbnail="", extractor="", extractor_key="", is_live=False, is_playlist=False, 
                      formats=[f2, f3, f1])
        
        self.selector.set_media_info(m)
        self.assertEqual(len(self.selector.video_formats), 3)
        # f1 should be first because 1080p, 60fps, avc1 (higher preference than vp9)
        self.assertEqual(self.selector.video_formats[0].format_id, "1")

    def test_audio_format_priority(self):
        f1 = FormatInfo("1", "webm", "", 0, "none", "opus", 128.0, 100, "", "audio_only")
        f2 = FormatInfo("2", "m4a", "", 0, "none", "mp4a", 128.0, 100, "", "audio_only")
        f3 = FormatInfo("3", "mp3", "", 0, "none", "mp3", 320.0, 300, "", "audio_only")
        
        m = MediaInfo(id="a1", title="A1", url="", uploader="", channel="", duration=10, 
                      thumbnail="", extractor="", extractor_key="", is_live=False, is_playlist=False, 
                      formats=[f1, f3, f2])
                      
        self.selector.set_media_info(m)
        # m4a (f2) should be first despite mp3 higher bitrate, because of codec priority
        self.assertEqual(self.selector.audio_formats[0].format_id, "2")
        
    def test_missing_filesize_and_bitrate(self):
        f1 = FormatInfo("1", "m4a", "", 0, "none", "mp4a", 0.0, 0, "", "audio_only")
        m = MediaInfo(id="a1", title="A1", url="", uploader="", channel="", duration=10, 
                      thumbnail="", extractor="", extractor_key="", is_live=False, is_playlist=False, 
                      formats=[f1])
        self.selector.set_media_info(m)
        self.selector.rb_audio.setChecked(True)
        # Combo format index 0 is Best, index 1 is the item
        text = self.selector.combo_format.itemText(1)
        self.assertIn("Unknown kbps", text)
        self.assertIn("Size unknown", text)

    @patch('subprocess.run')
    def test_playlist_edge_case(self, mock_run):
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = '{"_type": "playlist", "title": "PL", "entries": [{"title": "Good"}, {"title": "[Private video]"}, {"duration": null, "title": "No Dur"}]}\n'
        mock_run.return_value = mock_result
        
        service = YTDLPService("http")
        emitted = []
        def on_finished(x):
            emitted.append(x)
        service.finished_signal.connect(on_finished)
        service.run()
        
        m = emitted[0]
        self.assertTrue(m.is_playlist)
        self.assertEqual(m.playlist_info.total_items, 3)
        self.assertEqual(m.playlist_info.available_items, 2)
        self.assertEqual(m.playlist_info.unavailable_items, 1)

if __name__ == '__main__':
    unittest.main()
