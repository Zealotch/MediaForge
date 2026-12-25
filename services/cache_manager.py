import os
import json
import time
import hashlib
from pathlib import Path
from utils.paths import get_data_dir

class CacheManager:
    def __init__(self):
        self.data_dir = get_data_dir()
        self.cache_dir = os.path.join(self.data_dir, "cache")
        self.history_file = os.path.join(self.data_dir, "history.json")
        
        # Ensure directories exist
        Path(self.cache_dir).mkdir(parents=True, exist_ok=True)
        
        # Expiration time in seconds (24 hours)
        self.EXPIRATION_SECONDS = 24 * 60 * 60
        
    def _hash_url(self, url: str) -> str:
        return hashlib.md5(url.encode('utf-8')).hexdigest()
        
    # --- Cache Operations ---
    
    def get_cache(self, url: str) -> dict:
        """Returns the parsed JSON if cache exists and is fresh, else None."""
        cache_path = os.path.join(self.cache_dir, f"{self._hash_url(url)}.json")
        if not os.path.exists(cache_path):
            return None
            
        # Check expiration
        mtime = os.path.getmtime(cache_path)
        if time.time() - mtime > self.EXPIRATION_SECONDS:
            # Delete stale cache
            try:
                os.remove(cache_path)
            except:
                pass
            return None
            
        try:
            with open(cache_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except:
            return None
            
    def set_cache(self, url: str, raw_json: dict):
        """Saves the raw JSON data to cache."""
        if not raw_json:
            return
            
        cache_path = os.path.join(self.cache_dir, f"{self._hash_url(url)}.json")
        try:
            with open(cache_path, 'w', encoding='utf-8') as f:
                json.dump(raw_json, f)
        except Exception as e:
            print(f"Failed to write cache: {e}")
            
    # --- History Operations ---
    
    def get_history(self) -> list[str]:
        """Returns list of recent URLs."""
        if not os.path.exists(self.history_file):
            return []
            
        try:
            with open(self.history_file, 'r', encoding='utf-8') as f:
                history = json.load(f)
                if isinstance(history, list):
                    return history
        except:
            pass
        return []
        
    def add_history(self, url: str, max_items: int = 50):
        """Adds a URL to the top of the history, ensuring uniqueness and limit."""
        history = self.get_history()
        
        # Remove if already exists to push it to the top
        if url in history:
            history.remove(url)
            
        history.insert(0, url)
        
        # Keep only max_items
        history = history[:max_items]
        
        try:
            with open(self.history_file, 'w', encoding='utf-8') as f:
                json.dump(history, f, indent=4)
        except Exception as e:
            print(f"Failed to write history: {e}")
