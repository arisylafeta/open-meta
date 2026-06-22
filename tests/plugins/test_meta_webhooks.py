from __future__ import annotations

import hashlib
import hmac
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from gateway.config import Platform
from plugins.platforms.meta.dedup import MetaDedupStore
from plugins.platforms.meta.token_store import MetaTokenStore
from plugins.platforms.meta.types import MetaChannel, MetaPageConfig, MetaTenantConfig
from plugins.platforms.meta.webhooks import MetaWebhookHandler

# Ensure the dynamic ``meta`` platform pseudo-member is created before the
# webhook module tries to reference ``Platform.META``.
Platform("meta")


@pytest.fixture
def dedup_store(tmp_path):
    return MetaDedupStore(str(tmp_path / "test_meta.db"))


@pytest.fixture
def token_store():
    tenant = MetaTenantConfig(tenant_id="default")
    page = MetaPageConfig(
        page_id="123456",
        page_access_token="test_token",
        enabled_channels=[MetaChannel.MESSENGER],
    )
    tenant.pages["123456"] = page
    return MetaTokenStore(
        app_secret="test_secret",
        verify_token="verify_me",
        tenant_configs={"default": tenant},
    )


@pytest.fixture
def handler(token_store, dedup_store):
    h = MetaWebhookHandler(
        verify_token="verify_me",
        app_secret="test_secret",
        token_store=token_store,
        dedup_store=dedup_store,
        tenant_id="default",
    )
    h.set_message_callback(AsyncMock())
    return h


class TestSignatureVerification:
    def test_valid_signature(self, handler):
        body = b'{"object":"page","entry":[]}'
        sig = hmac.new(b"test_secret", body, hashlib.sha256).hexdigest()
        assert handler._verify_signature(body, f"sha256={sig}")

    def test_invalid_signature(self, handler):
        body = b'{"object":"page","entry":[]}'
        assert not handler._verify_signature(body, "sha256=invalid")

    def test_missing_signature(self, handler):
        body = b'{"object":"page","entry":[]}'
        assert not handler._verify_signature(body, "")

    def test_wrong_secret(self, handler):
        body = b'{"object":"page","entry":[]}'
        sig = hmac.new(b"wrong_secret", body, hashlib.sha256).hexdigest()
        assert not handler._verify_signature(body, f"sha256={sig}")


class TestMessengerPayloadParsing:
    def test_parse_text_message(self, handler):
        entry = {"id": "123456", "time": 1458692752478}
        item = {
            "sender": {"id": "sender_123"},
            "recipient": {"id": "123456"},
            "timestamp": 1458692752478,
            "message": {
                "mid": "mid.123",
                "text": "Hello!",
            },
        }
        event = handler._parse_messaging_event(entry, item, "123456", "default")
        assert event is not None
        assert event.text == "Hello!"
        assert event.message_id == "mid.123"
        assert event.source is not None
        assert event.source.platform is not None
        assert "meta:" in event.source.chat_id
        assert "sender_123" in event.source.chat_id

    @pytest.mark.asyncio
    async def test_parse_echo_filtered(self, handler):
        # Echo filtering happens during processing, not inside the pure parser.
        handler._message_callback = AsyncMock()
        entry = {"id": "123456", "time": 1458692752478}
        item = {
            "sender": {"id": "123456"},  # sender is the page itself = echo
            "recipient": {"id": "sender_123"},
            "timestamp": 1458692752478,
            "message": {
                "mid": "mid.echo",
                "text": "Reply",
                "is_echo": True,
            },
        }
        await handler._process_messaging_item(entry, item, "123456", "default")
        handler._message_callback.assert_not_awaited()  # Echo should be filtered out

    def test_parse_postback(self, handler):
        entry = {"id": "123456", "time": 1458692752478}
        item = {
            "sender": {"id": "sender_123"},
            "recipient": {"id": "123456"},
            "timestamp": 1458692752478,
            "postback": {
                "payload": "GET_STARTED",
                "title": "Get Started",
            },
        }
        event = handler._parse_messaging_event(entry, item, "123456", "default")
        assert event is not None
        assert "GET_STARTED" in event.text
