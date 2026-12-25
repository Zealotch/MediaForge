import unittest
import os
from unittest.mock import patch, MagicMock
from services.download_service import DownloadService
from core.media_info import MediaInfo

class TestPhase3(unittest.TestCase):
    def setUp(self):
        self.media = MediaInfo(id="v1", title="Test Video", url="http://test.com", uploader="", channel="", 
                               duration=10, thumbnail="", extractor="", extractor_key="", is_live=False, 
                               is_playlist=False, formats=[])
                               
    @patch('services.download_service.get_setting')
    @patch('services.download_service.get_ffmpeg_path')
    @patch('services.download_service.get_ytdlp_path')
    @patch('pathlib.Path.exists')
    def test_command_builder_audio_mp3(self, mock_exists, mock_ytdlp, mock_ffmpeg, mock_setting):
        mock_exists.return_value = True
        mock_ytdlp.return_value = "yt-dlp.exe"
        mock_ffmpeg.return_value = "ffmpeg.exe"
        
        def mock_setting_fn(cat, key, default=None):
            if key == "download_folder": return "D:\\Downloads"
            if key == "embed_metadata": return True
            if key == "embed_thumbnail": return False
            return default
            
        mock_setting.side_effect = mock_setting_fn
        
        svc = DownloadService(self.media, format_id="140", is_audio=True, audio_format="mp3")
        args = svc.build_args()
        
        self.assertIn("--extract-audio", args)
        self.assertIn("--audio-format", args)
        self.assertIn("mp3", args)
        self.assertIn("--embed-metadata", args)
        self.assertNotIn("--embed-thumbnail", args)
        
    @patch('services.download_service.get_setting')
    @patch('services.download_service.get_ffmpeg_path')
    @patch('services.download_service.get_ytdlp_path')
    @patch('pathlib.Path.exists')
    def test_command_builder_video(self, mock_exists, mock_ytdlp, mock_ffmpeg, mock_setting):
        mock_exists.return_value = True
        mock_ytdlp.return_value = "yt-dlp.exe"
        mock_ffmpeg.return_value = "ffmpeg.exe"
        
        def mock_setting_fn(cat, key, default=None):
            if key == "download_folder": return "D:\\Downloads"
            return default
            
        mock_setting.side_effect = mock_setting_fn
        
        svc = DownloadService(self.media, format_id="137", is_audio=False, audio_format="")
        args = svc.build_args()
        
        self.assertIn("-f", args)
        self.assertIn("137+bestaudio/best", args)
        self.assertNotIn("--extract-audio", args)

    @patch('subprocess.Popen')
    @patch('os.path.exists')
    @patch('os.path.getsize')
    def test_progress_parsing_and_completion(self, mock_getsize, mock_exists, mock_popen):
        mock_exists.return_value = True
        mock_getsize.return_value = 1024
        
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        
        # Simulate stdout lines
        lines = [
            "[download] Destination: D:\\Downloads\\Test Video.mp4\n",
            "[download]  50.0% of 10.0MiB at 1.0MiB/s ETA 00:05\n",
            "[Merger] Merging formats into \"D:\\Downloads\\Test Video.mp4\"\n"
        ]
        mock_proc.stdout.readline.side_effect = lines + [""]
        mock_popen.return_value = mock_proc
        
        svc = DownloadService(self.media, format_id="137", is_audio=False)
        
        states = []
        progresses = []
        finished_files = []
        
        svc.state_signal.connect(lambda s: states.append(s))
        svc.progress_signal.connect(lambda st, f, p, s, e, sz: progresses.append((st, p, s)))
        svc.finished_signal.connect(lambda f: finished_files.append(f))
        
        svc.run()
        
        self.assertIn("Downloading", states)
        self.assertIn("Processing", states)
        self.assertIn("Completed", states)
        
        self.assertEqual(len(progresses), 1)
        self.assertEqual(progresses[0][1], 50.0) # pct
        self.assertEqual(progresses[0][2], "1.0MiB/s") # speed
        
        self.assertEqual(finished_files[0], "D:\\Downloads\\Test Video.mp4")

if __name__ == '__main__':
    unittest.main()
