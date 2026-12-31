"""響應級磁碟快取：同一請求二次呼叫零網路（W2 驗收點）。"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from macro_fa.env import PROJECT_ROOT

DEFAULT_CACHE_DIR = PROJECT_ROOT / "data" / "cache"


class ResponseCache:
    """JSON 載荷磁碟快取，TTL 可配。key 為任意字串（內部 sha256 轉檔名）。"""

    def __init__(self, base_dir: Path | None = None):
        self.dir = base_dir or DEFAULT_CACHE_DIR

    # -- 內部 ----------------------------------------------------------------
    def _path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
        return self.dir / f"{digest}.json"

    # -- 公共介面 ------------------------------------------------------------
    def get(self, key: str, ttl: int | None = None) -> dict | None:
        """命中返回載荷；缺失或過期（age > ttl）返回 None。ttl=None 表示永不過期。"""
        path = self._path(key)
        if not path.exists():
            return None
        if ttl is not None:
            age = time.time() - path.stat().st_mtime
            if age > ttl:
                return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def set(self, key: str, payload: dict) -> None:
        """原子寫入（tmp + replace，避免半截檔案）。"""
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self._path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self._path(key))
