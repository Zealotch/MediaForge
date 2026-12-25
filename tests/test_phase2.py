import unittest
from unittest.mock import patch, MagicMock
from core.media_info import MediaInfo, FormatInfo, PlaylistMetadata
from services.ytdlp_service import YTDLPService
from core.validators import check_executable

class TestPhase2(unittest.TestCase):
    def test_format_parsing(self):
        f = FormatInfo(
            format_id="137", ext="mp4", resolution="1920x1080", fps=60.0,
            vcodec="avc1", acodec="none", bitrate=3000.0, filesize_approx=15000000,
            format_note="1080p", type="video_only"
        )
        self.assertEqual(f.type, "video_only")
        self.assertEqual(f.resolution, "1920x1080")
        
    def test_media_info_playlist(self):
        pl = PlaylistMetadata(title="My Playlist", uploader="Channel", total_items=5, available_items=5, unavailable_items=0, type="playlist")
        m = MediaInfo(
            id="PL123", title="My Playlist", url="http", uploader="Channel", channel="Channel",
            duration=0, thumbnail="", extractor="youtube:playlist", extractor_key="YoutubeTab",
            is_live=False, is_playlist=True, playlist_info=pl
        )
        self.assertTrue(m.is_playlist)
        self.assertEqual(m.playlist_info.total_items, 5)
        
    @patch('subprocess.run')
    def test_analyze_single_media(self, mock_run):
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = '{"id": "123", "_type": "video", "title": "Test Video", "duration": 120, "extractor": "youtube"}\n'
        mock_run.return_value = mock_result
        
        service = YTDLPService("http://test")
        
        emitted_data = []
        def on_finished(x):
            emitted_data.append(x)
        service.finished_signal.connect(on_finished)
        
        service.run()
        
        self.assertEqual(len(emitted_data), 1)
        media = emitted_data[0]
        self.assertFalse(media.is_playlist)
        self.assertEqual(media.title, "Test Video")

    @patch('subprocess.run')
    def test_analyze_playlist(self, mock_run):
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = '{"id": "PL123", "_type": "playlist", "title": "Test Playlist", "entries": [{}, {}], "extractor": "youtube:playlist"}\n'
        mock_run.return_value = mock_result
        
        service = YTDLPService("http://test")
        emitted_data = []
        def on_finished(x):
            emitted_data.append(x)
        service.finished_signal.connect(on_finished)
        
        service.run()
        
        media = emitted_data[0]
        self.assertTrue(media.is_playlist)
        self.assertEqual(media.playlist_info.total_items, 2)
        
    @patch('subprocess.run')
    def test_analyze_error(self, mock_run):
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stderr = "HTTP Error 403"
        mock_run.return_value = mock_result
        
        service = YTDLPService("http://test")
        emitted_errors = []
        def on_error(short, log):
            emitted_errors.append((short, log))
        service.error_signal.connect(on_error)
        
        service.run()
        
        self.assertEqual(len(emitted_errors), 1)
        self.assertIn("HTTP 403 Forbidden", emitted_errors[0][0])

if __name__ == '__main__':
    unittest.main()
