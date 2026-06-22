from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from plugins.platforms.meta.send import MetaSendClient
from plugins.platforms.meta.types import MetaChannel


class TestMetaSendClient:
    @pytest.fixture
    def client(self):
        mock_http = AsyncMock()
        return MetaSendClient(
            api_version="v25.0",
            page_access_token="test_token",
            http_client=mock_http,
        )

    @pytest.mark.asyncio
    async def test_send_text_success(self, client):
        client._client.post = AsyncMock(
            return_value=MagicMock(
                status_code=200,
                is_success=True,
                json=lambda: {"message_id": "mid.123", "recipient_id": "sender_123"},
            )
        )
        result = await client.send_text(
            "page_123", "sender_123", "Hello!", MetaChannel.MESSENGER
        )
        assert result["success"] is True
        assert result["message_id"] == "mid.123"

    @pytest.mark.asyncio
    async def test_send_text_invalid_token(self, client):
        client._client.post = AsyncMock(
            return_value=MagicMock(
                status_code=401,
                is_success=False,
                json=lambda: {
                    "error": {
                        "message": "Invalid OAuth access token.",
                        "code": 190,
                    }
                },
            )
        )
        result = await client.send_text(
            "page_123", "sender_123", "Hello!", MetaChannel.MESSENGER
        )
        assert result["success"] is False
        error = result["error"].lower()
        assert "token" in error or "auth" in error

    @pytest.mark.asyncio
    async def test_send_text_window_closed(self, client):
        client._client.post = AsyncMock(
            return_value=MagicMock(
                status_code=400,
                is_success=False,
                json=lambda: {
                    "error": {
                        "message": "Messaging window closed",
                        "code": 1545041,
                    }
                },
            )
        )
        result = await client.send_text(
            "page_123", "sender_123", "Hello!", MetaChannel.MESSENGER
        )
        assert result["success"] is False
        assert "window" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_instagram_chunking(self, client):
        # Instagram has a 1000 character limit.
        long_text = "A" * 2500
        client._client.post = AsyncMock(
            return_value=MagicMock(
                status_code=200,
                is_success=True,
                json=lambda: {"message_id": "mid.chunk"},
            )
        )
        result = await client.send_text(
            "page_123", "sender_123", long_text, MetaChannel.INSTAGRAM
        )
        assert result["success"] is True
        # Should have been called multiple times for chunking.
        assert client._client.post.call_count > 1
