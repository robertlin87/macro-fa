"""環境自檢入口（與 macro-fa doctor 同源，便於乾淨環境直接執行）。

用法: uv run python scripts/setup_check.py
"""

from __future__ import annotations

import sys
from pathlib import Path

for stream in (sys.stdout, sys.stderr):  # Windows 內碼表 936 規避
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from macro_fa.utils.check import run_checks  # noqa: E402

if __name__ == "__main__":
    report = run_checks()
    print(report.render())
    sys.exit(report.exit_code)
