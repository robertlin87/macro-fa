"""釋出儲存旁路（Phase 3 M4）：檔案旁路的釋出記錄，供離線測試與研究/回放 lane 使用。

職責邊界（不替代 PostgreSQL，正式事實源仍是 PG）：
- 研究與回放 lane 無權更新正式指標（lane != prod 時不寫 current 指標）；
- 相同 run_id 重複提交只發布一次；
- 用檔案旁路讓三段事務的「lane 隔離 / 冪等」紀律可離線驗證，不依賴 DB。

正式釋出鏈路接入 PG 時，本旁路作為可執行的最小替代，欄位與 publication_history 對齊。
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from macro_fa.env import PROJECT_ROOT

PUBLICATION_DIR = PROJECT_ROOT / "data" / "publications"


class PublicationStore:
    """檔案旁路釋出記錄：current 指標 + 釋出歷史。離線可測、無外部依賴。"""

    def __init__(self, base_dir: Path | None = None):
        self.dir = base_dir or PUBLICATION_DIR
        self.dir.mkdir(parents=True, exist_ok=True)
        self._pointer_path = self.dir / "current.json"
        self._history_path = self.dir / "history.jsonl"

    # -- 內部 -----------------------------------------------------------------
    def _load_pointer(self) -> dict:
        if not self._pointer_path.exists():
            return {}
        try:
            data = json.loads(self._pointer_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _atomic_write(self, path: Path, text: str) -> None:
        tmp = path.with_name(path.name + f".{uuid.uuid4().hex}.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    # -- 查詢 -----------------------------------------------------------------
    def current(self, symbol: str) -> dict | None:
        ptr = self._load_pointer()
        return ptr.get(symbol)

    def is_current_valid(self, symbol: str, now: datetime) -> bool:
        """當前正式方向是否仍有效（未到 valid_until）。無記錄返回 False。"""
        cur = self.current(symbol)
        if not cur:
            return False
        vu = datetime.fromisoformat(cur["valid_until"])
        return vu.tzinfo is not None and vu > now

    # -- 釋出 -----------------------------------------------------------------
    def publish(
        self,
        symbol: str,
        *,
        run_id: str,
        bias: str,
        as_of: datetime,
        timestamp: datetime,
        available_at: datetime,
        valid_until: datetime,
        lane: str = "prod",
        trigger_codes: list[str] | None = None,
        change_reason_codes: list[str] | None = None,
    ) -> dict:
        """釋出一次結果。lane != prod 時只寫歷史、不更新正式 current 指標。

        冪等：同一 run_id 重複釋出不產生第二條記錄；不重寫不同 run 的歷史。
        """
        existing = self.last_run_record(run_id)
        if existing is not None:
            return existing  # 重複提交只返回既有記錄

        rec = {
            "symbol": symbol,
            "run_id": run_id,
            "bias": bias,
            "as_of": as_of.isoformat(),
            "timestamp": timestamp.isoformat(),
            "available_at": available_at.isoformat(),
            "valid_until": valid_until.isoformat(),
            "lane": lane,
            "trigger_codes": trigger_codes or [],
            "change_reason_codes": change_reason_codes or [],
            "published_at": datetime.now(timezone.utc).isoformat(),
        }
        with open(self._history_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")

        if lane == "prod":
            ptr = self._load_pointer()
            ptr[symbol] = {
                "run_id": run_id,
                "bias": bias,
                "valid_until": valid_until.isoformat(),
            }
            self._atomic_write(
                self._pointer_path,
                json.dumps(ptr, ensure_ascii=False, indent=2, sort_keys=True),
            )
        return rec

    def last_run_record(self, run_id: str) -> dict | None:
        if not self._history_path.exists():
            return None
        for line in self._history_path.read_text(encoding="utf-8").splitlines():
            if line.strip() and json.loads(line).get("run_id") == run_id:
                return json.loads(line)
        return None