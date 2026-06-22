from __future__ import annotations

from datetime import datetime, timezone

import pytest

from plugins.platforms.meta.dedup import MetaDedupStore


class TestMetaDedupStore:
    def test_check_and_mark_new(self, tmp_path):
        store = MetaDedupStore(str(tmp_path / "test_meta.db"))
        assert store.check_and_mark(
            "meta:p:messenger:mid1",
            tenant_id="t",
            page_id="p",
            channel="messenger",
            mid="mid1",
        )
        store.close()

    def test_check_and_mark_duplicate(self, tmp_path):
        store = MetaDedupStore(str(tmp_path / "test_meta.db"))
        store.check_and_mark(
            "meta:p:messenger:mid1",
            tenant_id="t",
            page_id="p",
            channel="messenger",
            mid="mid1",
        )
        assert not store.check_and_mark(
            "meta:p:messenger:mid1",
            tenant_id="t",
            page_id="p",
            channel="messenger",
            mid="mid1",
        )
        store.close()

    def test_is_duplicate(self, tmp_path):
        store = MetaDedupStore(str(tmp_path / "test_meta.db"))
        store.mark_processed(
            "key1",
            tenant_id="t",
            page_id="p",
            channel="messenger",
            mid="mid1",
        )
        assert store.is_duplicate("key1")
        assert not store.is_duplicate("key2")
        store.close()

    def test_persistence_across_connections(self, tmp_path):
        db_path = str(tmp_path / "test_meta.db")
        store1 = MetaDedupStore(db_path)
        store1.check_and_mark(
            "meta:p:messenger:mid1",
            tenant_id="t",
            page_id="p",
            channel="messenger",
            mid="mid1",
        )
        store1.close()

        store2 = MetaDedupStore(db_path)
        assert not store2.check_and_mark(
            "meta:p:messenger:mid1",
            tenant_id="t",
            page_id="p",
            channel="messenger",
            mid="mid1",
        )
        store2.close()

    def test_window_tracking(self, tmp_path):
        store = MetaDedupStore(str(tmp_path / "test_meta.db"))
        now = datetime.now(timezone.utc).isoformat()
        store.update_last_customer_message(
            "meta:t:p:messenger:s",
            tenant_id="t",
            page_id="p",
            channel="messenger",
            sender_id="s",
            timestamp=now,
        )
        assert store.is_within_24h_window("meta:t:p:messenger:s")
        assert not store.is_within_24h_window("meta:t:p:messenger:other")
        store.close()

    def test_cleanup_old(self, tmp_path):
        store = MetaDedupStore(str(tmp_path / "test_meta.db"))
        store.check_and_mark(
            "old_key",
            tenant_id="t",
            page_id="p",
            channel="messenger",
            mid="old_mid",
        )
        deleted = store.cleanup_old(days=0)  # Delete everything older than 0 days
        assert deleted >= 1
        store.close()
