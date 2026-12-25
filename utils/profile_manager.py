import json
import os
from pathlib import Path
from typing import Dict, List, Optional

from core.profile import DownloadProfile
from utils.paths import get_base_dir

_profiles_cache: Dict[str, DownloadProfile] = {}
_profiles_loaded = False

def get_profiles_path() -> Path:
    return get_base_dir() / "profiles.json"

def get_builtin_profiles() -> List[DownloadProfile]:
    return [
        DownloadProfile(
            name="Music M4A",
            is_builtin=True,
            mode="Audio",
            audio_format="m4a",
            video_quality="1080p",
            metadata_enabled=True,
            cover_enabled=True,
            use_playlist_as_album=True,
            output_dir=""
        ),
        DownloadProfile(
            name="Music Opus",
            is_builtin=True,
            mode="Audio",
            audio_format="opus",
            video_quality="1080p",
            metadata_enabled=True,
            cover_enabled=True,
            use_playlist_as_album=True,
            output_dir=""
        ),
        DownloadProfile(
            name="Music MP3",
            is_builtin=True,
            mode="Audio",
            audio_format="mp3",
            video_quality="1080p",
            metadata_enabled=True,
            cover_enabled=True,
            use_playlist_as_album=True,
            output_dir=""
        ),
        DownloadProfile(
            name="Video 1080p",
            is_builtin=True,
            mode="Video",
            audio_format="m4a",
            video_quality="1080p",
            metadata_enabled=True,
            cover_enabled=False,
            use_playlist_as_album=False,
            output_dir=""
        ),
        DownloadProfile(
            name="Video Best",
            is_builtin=True,
            mode="Video",
            audio_format="m4a",
            video_quality="best",
            metadata_enabled=True,
            cover_enabled=False,
            use_playlist_as_album=False,
            output_dir=""
        )
    ]

def load_profiles() -> Dict[str, DownloadProfile]:
    global _profiles_cache, _profiles_loaded
    if _profiles_loaded:
        return _profiles_cache
        
    path = get_profiles_path()
    if not path.exists():
        _reset_builtins()
        return _profiles_cache
        
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            
        _profiles_cache.clear()
        for k, v in data.items():
            _profiles_cache[k] = DownloadProfile.from_dict(v)
            
        # Ensure built-ins always exist if not explicitly deleted by user,
        # but to keep it simple, if it's missing, let's restore it.
        # Actually, let's always inject built-ins if they are completely missing from the file
        # BUT if the user modified a built-in? We said "If user edits built-in, make a Custom copy".
        # This implies built-ins are immutable. We should enforce they exist.
        _enforce_builtins()
            
    except Exception:
        _reset_builtins()
        
    _profiles_loaded = True
    return _profiles_cache

def _enforce_builtins():
    global _profiles_cache
    changed = False
    for p in get_builtin_profiles():
        if p.name not in _profiles_cache or not _profiles_cache[p.name].is_builtin:
            _profiles_cache[p.name] = p
            changed = True
    if changed:
        save_profiles()

def _reset_builtins():
    global _profiles_cache, _profiles_loaded
    # Keep custom profiles, replace builtins
    new_cache = {k: v for k, v in _profiles_cache.items() if not v.is_builtin}
    for p in get_builtin_profiles():
        new_cache[p.name] = p
    _profiles_cache = new_cache
    _profiles_loaded = True
    save_profiles()

def save_profiles():
    global _profiles_cache
    path = get_profiles_path()
    try:
        data = {k: v.to_dict() for k, v in _profiles_cache.items()}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)
    except Exception as e:
        print(f"[PROFILES] Failed to save profiles: {e}")

def get_profile(name: str) -> Optional[DownloadProfile]:
    profiles = load_profiles()
    return profiles.get(name)

def save_profile(profile: DownloadProfile):
    profiles = load_profiles()
    profiles[profile.name] = profile
    save_profiles()

def delete_profile(name: str) -> bool:
    profiles = load_profiles()
    if name in profiles:
        # Don't allow deleting builtin directly, but if forced, we allow it (though it comes back on reload)
        del profiles[name]
        save_profiles()
        return True
    return False

def reset_builtin_profiles():
    _reset_builtins()
