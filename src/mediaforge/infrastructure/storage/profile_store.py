"""Thread-safe download profile store in `<data_dir>/profiles.json` with v1 migration."""

from __future__ import annotations

import copy
import json
import logging
import threading

from mediaforge.domain.models.profile import DownloadProfile, builtin_profiles
from mediaforge.infrastructure.storage.app_paths import AppPaths
from mediaforge.infrastructure.storage.atomic_io import atomic_write_json

logger = logging.getLogger("mediaforge.infrastructure.storage.profile_store")


class ProfileStore:
    """Manages built-in and user-defined DownloadProfiles with atomic persistence."""

    def __init__(self, paths: AppPaths) -> None:
        self._paths = paths
        self._lock = threading.RLock()
        self._profiles: dict[str, DownloadProfile] = {}
        self.load()

    def load(self) -> dict[str, DownloadProfile]:
        """Load profiles from `<data_dir>/profiles.json`, migrating legacy root file once."""
        with self._lock:
            target = self._paths.profiles_path
            legacy = self._paths.legacy_profiles_path

            source_path = target
            migrated = False
            if not target.exists() and legacy.exists() and legacy != target:
                logger.info("Migrating legacy profiles from %s to %s", legacy, target)
                source_path = legacy
                migrated = True

            self._profiles.clear()
            loaded_ok = False
            if source_path.exists():
                try:
                    raw = json.loads(source_path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        for key, val in raw.items():
                            if isinstance(val, dict):
                                profile = DownloadProfile.from_dict(val)
                                self._profiles[profile.name or str(key)] = profile
                        loaded_ok = True
                except (OSError, json.JSONDecodeError) as exc:
                    logger.warning("Failed to parse profiles from %s: %s", source_path, exc)

            builtins_changed = self._enforce_builtins_unlocked()
            if migrated or not loaded_ok or builtins_changed or not target.exists():
                self._persist_unlocked()

            return copy.deepcopy(self._profiles)

    def list_profiles(self) -> list[DownloadProfile]:
        with self._lock:
            return [copy.deepcopy(p) for p in self._profiles.values()]

    def get(self, name: str) -> DownloadProfile | None:
        with self._lock:
            p = self._profiles.get(name)
            return copy.deepcopy(p) if p is not None else None

    def save(self, profile: DownloadProfile) -> None:
        """Save or update a profile. Built-in names cannot be overwritten as custom."""
        with self._lock:
            existing = self._profiles.get(profile.name)
            if existing is not None and existing.is_builtin and not profile.is_builtin:
                raise ValueError(f"Cannot overwrite built-in profile '{profile.name}'.")
            self._profiles[profile.name] = copy.deepcopy(profile)
            self._persist_unlocked()

    def delete(self, name: str) -> bool:
        """Delete a custom profile. Returns False if missing or built-in."""
        with self._lock:
            existing = self._profiles.get(name)
            if existing is None or existing.is_builtin:
                return False
            del self._profiles[name]
            self._persist_unlocked()
            return True

    def reset_builtins(self) -> None:
        """Restore all canonical built-in profiles while preserving custom profiles."""
        with self._lock:
            customs = {k: v for k, v in self._profiles.items() if not v.is_builtin}
            self._profiles = {p.name: p for p in builtin_profiles()}
            self._profiles.update(customs)
            self._persist_unlocked()

    def _enforce_builtins_unlocked(self) -> bool:
        changed = False
        for bp in builtin_profiles():
            current = self._profiles.get(bp.name)
            if current is None or current.to_dict() != bp.to_dict():
                self._profiles[bp.name] = bp
                changed = True
        return changed

    def _persist_unlocked(self) -> None:
        payload = {name: p.to_dict() for name, p in self._profiles.items()}
        try:
            atomic_write_json(self._paths.profiles_path, payload)
        except OSError as exc:
            logger.error("Failed to save profiles to %s: %s", self._paths.profiles_path, exc)
