"""磁碟快取單測（離線）。"""

from __future__ import annotations

from macro_fa.providers.cache import ResponseCache


def test_set_get_roundtrip(tmp_path):
    c = ResponseCache(base_dir=tmp_path)
    assert c.get("k1") is None
    c.set("k1", {"a": 1, "中文": "值"})
    assert c.get("k1") == {"a": 1, "中文": "值"}


def test_ttl_expiry(tmp_path):
    c = ResponseCache(base_dir=tmp_path)
    c.set("k1", {"a": 1})
    assert c.get("k1", ttl=3600) == {"a": 1}
    assert c.get("k1", ttl=0) is None  # age > 0 → 過期


def test_corrupt_file_returns_none(tmp_path):
    c = ResponseCache(base_dir=tmp_path)
    c.set("k1", {"a": 1})
    c._path("k1").write_text("{corrupt", encoding="utf-8")
    assert c.get("k1") is None
