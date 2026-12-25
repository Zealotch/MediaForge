import re
import os
from pathlib import Path
from core.media_info import MediaInfo

def sanitize_filename(name: str) -> str:
    """
    Sanitize a filename by removing Windows-invalid characters but keeping Unicode.
    Invalid characters on Windows: < > : " / \ | ? *
    """
    if not name:
        return ""
    
    # Replace invalid chars with an underscore or just remove them.
    # Usually replacing with an underscore or a similar unicode char is better,
    # but removing them or replacing with a space is also fine. Let's replace with an underscore.
    # Actually yt-dlp removes them or replaces with similar unicode (e.g. full-width colon).
    # We will just strip them or replace with underscore to be safe.
    invalid_chars = r'[<>:"/\\|?*]'
    sanitized = re.sub(invalid_chars, '_', name)
    
    # Remove trailing dots or spaces
    sanitized = sanitized.rstrip(' .')
    
    if not sanitized:
        return "Unknown"
        
    return sanitized

def evaluate_template(template: str, context: dict) -> str:
    """
    Evaluates a yt-dlp style template like %(artist,uploader|Unknown Artist)s
    """
    # Regex to match %(field,fallback|default)s
    # Pattern: %\((?P<fields>[^|)]+)(?:\|(?P<default>[^)]+))?\)s
    # However, formatting strings can also have zero padding, like %(playlist_index)02d
    
    # We will not implement a full yt-dlp template engine, just a basic one for UI preview
    # because yt-dlp itself will do the final resolution for the actual file.
    
    def replacer(match):
        inner = match.group(1) # e.g. "artist,uploader|Unknown Artist" or "playlist_index"
        fmt = match.group(2) # e.g. "s" or "02d"
        
        parts = inner.split('|', 1)
        fields = parts[0].split(',')
        default = parts[1] if len(parts) > 1 else "Unknown"
        
        for field in fields:
            field = field.strip()
            if field in context and context[field]:
                val = context[field]
                # Apply format
                try:
                    if 'd' in fmt:
                        return f"%{fmt}" % int(val)
                    else:
                        return f"%{fmt}" % str(val)
                except:
                    return str(val)
                    
        return default
        
    # Match %(...)fmt
    pattern = r'%\((.*?)\)([0-9]*[a-z])'
    resolved = re.sub(pattern, replacer, template)
    
    # Path sanitization step: Split by slash, sanitize each part, rejoin.
    parts = []
    for part in resolved.split('/'):
        parts.append(sanitize_filename(part))
        
    return '/'.join(parts).strip('/')

def build_context(media_info: MediaInfo, ext: str = "ext") -> dict:
    """Build a context dictionary mimicking yt-dlp output for templating."""
    context = {
        "title": getattr(media_info, "title", ""),
        "id": getattr(media_info, "id", ""),
        "ext": ext,
        "artist": getattr(media_info, "artist", ""),
        "album": getattr(media_info, "album", ""),
        "playlist_title": getattr(media_info, "playlist_title", ""),
        "playlist_index": getattr(media_info, "playlist_index", 1) or 1,
        "uploader": getattr(media_info, "uploader", ""),
        "channel": getattr(media_info, "channel", "")
    }
    return context

def resolve_output_path(root_folder: str, folder_template: str, filename_template: str, 
                        media_info: MediaInfo, ext: str = "ext") -> str:
    """
    Preview what the final output path might look like.
    Returns the absolute path.
    """
    if not root_folder:
        root_folder = str(Path.home() / "Downloads" / "Media")
        
    context = build_context(media_info, ext)
    
    resolved_folder = evaluate_template(folder_template, context) if folder_template else ""
    resolved_filename = evaluate_template(filename_template, context) if filename_template else f"{sanitize_filename(media_info.title)}.{ext}"
    
    # Combine
    if resolved_folder:
        full_path = Path(root_folder) / resolved_folder / resolved_filename
    else:
        full_path = Path(root_folder) / resolved_filename
        
    # Normalize slashes
    return str(full_path.resolve())

def translate_template_to_ytdlp(template: str) -> str:
    """
    Translates a simple template into a robust yt-dlp template with fallbacks.
    e.g. %(artist)s -> %(artist,uploader|Unknown Artist)s
    """
    if not template:
        return ""
        
    # Replace simple variables with their fallback versions
    # We only replace them if they don't already have fallbacks
    
    replacements = {
        r'%\(artist\)s': r'%(artist,uploader|Unknown Artist)s',
        r'%\(album\)s': r'%(album,playlist_title|Unknown Album)s',
        r'%\(channel\)s': r'%(channel,uploader|Unknown Channel)s',
    }
    
    translated = template
    for pattern, rep in replacements.items():
        translated = re.sub(pattern, rep, translated)
        
    return translated

def strip_playlist_index_from_template(template: str) -> str:
    """
    Removes %(playlist_index)s or %(playlist_index)02d from the template.
    Used for Batch Download where yt-dlp doesn't know the playlist index.
    """
    if not template:
        return ""
    
    # Remove the playlist_index variable and any trailing spaces/dashes that are left behind
    stripped = re.sub(r'%\(playlist_index\)[0-9a-z]*', '', template)
    # Cleanup prefix like " - " if it was at the start
    stripped = stripped.strip(' -_')
    return stripped

def is_path_too_long(path: str) -> bool:
    """Check if the path exceeds Windows MAX_PATH (260) threshold safely."""
    # We use 250 as a warning threshold to leave room for extensions or renames.
    return len(path) > 250
