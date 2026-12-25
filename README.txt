# MediaForge

MediaForge is a fast and robust desktop application for downloading media from YouTube and other supported websites, powered by yt-dlp and FFmpeg.

## Portable Usage
This is a Portable release. Simply extract the folder to a location of your choice and run `MediaForge.exe`.

- **Data location**: Your database, config, and settings are saved automatically in the `data/` folder next to the executable. If this folder is not writable (e.g. you placed the app in `C:\Program Files`), MediaForge will fall back to using your `%APPDATA%\MediaForge\data` folder.
- **Logs**: Application logs and crash logs are stored in `data/logs/`.
- **Cache**: Thumbnail cache is stored in `data/cache/`.
- **Downloads**: By default, MediaForge will create a `downloads/` folder inside the `data/` directory. You can change your preferred download location anytime in the Settings menu.

## Bundled Dependencies
This package includes the necessary runtime binaries to work out of the box:
- `bin/yt-dlp.exe`
- `bin/ffmpeg.exe`

If you need to manually update `yt-dlp.exe` due to YouTube API changes, you can simply download the latest `yt-dlp.exe` and overwrite the file in the `bin/` folder. MediaForge will automatically detect the new version.

## Backup
To backup your history, presets, and queue, simply copy the `data/app.db` and `data/config.json` files to a safe location. Or use the "Backup Database" button in Settings > Diagnostics.
