import unittest
from unittest.mock import patch, MagicMock
from services.thumbnail_service import ThumbnailThread
import os

class TestThumbnail(unittest.TestCase):
    @patch('services.thumbnail_service.urllib.request.urlopen')
    def test_thumbnail_download_success(self, mock_urlopen):
        mock_response = MagicMock()
        mock_response.read.return_value = b"fake_image_bytes"
        mock_response.__enter__.return_value = mock_response
        mock_urlopen.return_value = mock_response
        
        thread = ThumbnailThread("test_id", "http://test.com/img.jpg")
        
        emitted = []
        def on_finished(success, data):
            emitted.append((success, data))
        thread.finished_signal.connect(on_finished)
        
        thread.run()
        
        self.assertEqual(len(emitted), 1)
        self.assertTrue(emitted[0][0])
        self.assertEqual(emitted[0][1], b"fake_image_bytes")
        
        # Cleanup cache if created
        cache_file = "data/cache/thumbnails/test_id.jpg"
        if os.path.exists(cache_file):
            os.remove(cache_file)

    @patch('services.thumbnail_service.urllib.request.urlopen')
    def test_thumbnail_download_404(self, mock_urlopen):
        import urllib.error
        mock_urlopen.side_effect = urllib.error.HTTPError("url", 404, "Not Found", {}, None)
        
        thread = ThumbnailThread("test_id_404", "http://test.com/img.jpg")
        emitted = []
        def on_finished(success, data):
            emitted.append((success, data))
        thread.finished_signal.connect(on_finished)
        
        thread.run()
        
        self.assertEqual(len(emitted), 1)
        self.assertFalse(emitted[0][0])
        self.assertIn("HTTP Error 404", emitted[0][1])

    def test_thumbnail_invalid_url(self):
        thread = ThumbnailThread("test_id", "")
        emitted = []
        def on_finished(success, data):
            emitted.append((success, data))
        thread.finished_signal.connect(on_finished)
        
        thread.run()
        self.assertFalse(emitted[0][0])
        self.assertIn("Invalid URL", emitted[0][1])

if __name__ == '__main__':
    unittest.main()
