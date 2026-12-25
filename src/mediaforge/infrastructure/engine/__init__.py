"""Media engine adapters wrapping yt-dlp and FFmpeg CLI execution.

Layer rule: Builds commands from domain models, parses structured `--progress-template`
output, and enforces cookie-free, deterministic media & metadata pipelines.
"""
