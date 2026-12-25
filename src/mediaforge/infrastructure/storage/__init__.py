"""Filesystem storage adapters: atomic JSON config/profiles, analysis & thumbnail caches.

Layer rule: All JSON/file persistence uses atomic temp-file + `os.replace()` writes
and resolves directories strictly through `infrastructure.platform`.
"""
