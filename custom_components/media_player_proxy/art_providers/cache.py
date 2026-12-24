"""Size-capped poster cache on disk (no Home Assistant imports).

All methods do blocking I/O and must run in an executor.
"""

import contextlib
import hashlib
import os
from pathlib import Path
import tempfile


class PosterCache:
    """Keep downloaded posters, evicting the least recently used."""

    def __init__(self, directory: str | Path, max_bytes: int) -> None:
        """Initialize."""
        self._directory = Path(directory)
        self._max_bytes = max_bytes

    def path_for(self, url: str) -> Path:
        """Return the file that holds, or would hold, this URL."""
        suffix = ".png" if url.lower().endswith(".png") else ".jpg"
        return self._directory / (hashlib.sha256(url.encode()).hexdigest() + suffix)

    def get(self, url: str) -> Path | None:
        """Return the cached file and mark it as recently used."""
        path = self.path_for(url)
        try:
            os.utime(path)
        except OSError:
            return None
        return path

    def put(self, url: str, content: bytes) -> Path | None:
        """Store a poster. Return None if it cannot be kept."""
        if len(content) > self._max_bytes:
            return None
        path = self.path_for(url)
        try:
            self._directory.mkdir(parents=True, exist_ok=True)
            # Write then rename so a reader never sees a partial file.
            with tempfile.NamedTemporaryFile(dir=self._directory, delete=False) as tmp:
                tmp.write(content)
            os.replace(tmp.name, path)
        except OSError:
            return None
        self._prune(keep=path)
        return path

    def _prune(self, keep: Path) -> None:
        files = []
        for file in self._directory.iterdir():
            with contextlib.suppress(OSError):
                stat = file.stat()
                files.append((stat.st_mtime, stat.st_size, file))
        total = sum(size for _, size, _ in files)
        for _, size, file in sorted(files):
            if total <= self._max_bytes:
                break
            if file == keep:
                continue
            with contextlib.suppress(OSError):
                file.unlink()
                total -= size
