"""
Meta Graph API send client for Hermes Agent.

Handles outbound messages for both Facebook Messenger and Instagram DMs
through the shared ``/{page_id}/messages`` Graph API endpoint.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Optional

try:
    import httpx

    HTTPX_AVAILABLE = True
except ImportError:
    HTTPX_AVAILABLE = False
    httpx = None  # type: ignore[assignment]

from .types import MetaChannel

GRAPH_API_BASE = "https://graph.facebook.com"
logger = logging.getLogger(__name__)

# Carrier limits for text messages.
TEXT_LIMITS: dict[MetaChannel, int] = {
    MetaChannel.INSTAGRAM: 1000,
    MetaChannel.MESSENGER: 2000,
}


class MetaSendClient:
    """Send messages through Meta's Graph API."""

    def __init__(
        self,
        api_version: str = "v25.0",
        page_access_token: str = "",
        http_client: httpx.AsyncClient | None = None,
    ):
        self._api_version = api_version
        self._page_access_token = page_access_token

        if http_client is not None:
            self._client = http_client
            self._own_client = False
        elif HTTPX_AVAILABLE and httpx is not None:
            self._client = httpx.AsyncClient(timeout=30.0)
            self._own_client = True
        else:
            self._client = None
            self._own_client = False

    # ── Public send methods ──────────────────────────────────────────────────

    async def send_text(
        self,
        page_id: str,
        recipient_id: str,
        text: str,
        channel: MetaChannel = MetaChannel.MESSENGER,
        reply_to_mid: str | None = None,
        messaging_type: str = "RESPONSE",
        tag: str | None = None,
    ) -> dict:
        """Send a text message, chunking if it exceeds the channel limit."""
        if self._client is None:
            return {"success": False, "error": "Meta API error: httpx not available"}

        limit = TEXT_LIMITS.get(channel, TEXT_LIMITS[MetaChannel.MESSENGER])
        chunks = _chunk_text(text, limit)
        if not chunks:
            chunks = [text]

        last_result: dict = {"success": True, "message_id": None}
        for idx, chunk in enumerate(chunks):
            body: dict[str, Any] = {
                "recipient": {"id": recipient_id},
                "messaging_type": messaging_type,
                "message": {"text": chunk},
            }
            if tag:
                body["messaging_type"] = "MESSAGE_TAG"
                body["tag"] = tag

            if idx == 0 and reply_to_mid:
                body["message"]["reply_to"] = {"mid": reply_to_mid}

            result = await self._post_messages(page_id, body)
            if not result.get("success"):
                return result

            last_result = result

            if idx < len(chunks) - 1:
                await asyncio.sleep(0.1)

        return last_result

    async def send_typing(self, page_id: str, recipient_id: str) -> None:
        """Send a typing indicator; errors are logged but not raised."""
        if self._client is None:
            logger.warning("Meta typing indicator skipped: httpx not available")
            return

        body = {
            "recipient": {"id": recipient_id},
            "sender_action": "typing_on",
        }
        result = await self._post_messages(page_id, body)
        if not result.get("success"):
            logger.warning(
                "Meta typing indicator failed for page_id=%s recipient_id=%s: %s",
                page_id,
                recipient_id,
                result.get("error"),
            )

    async def send_image(
        self,
        page_id: str,
        recipient_id: str,
        image_url: str,
        caption: str | None = None,
        channel: MetaChannel = MetaChannel.MESSENGER,
    ) -> dict:
        """Send an image attachment.

        Note: Meta's Graph API attachment payload does not support a caption
        field, so ``caption`` is currently ignored.
        """
        return await self.send_attachment(
            page_id, recipient_id, "image", image_url, channel=channel
        )

    async def send_attachment(
        self,
        page_id: str,
        recipient_id: str,
        attachment_type: str,
        url: str,
        channel: MetaChannel = MetaChannel.MESSENGER,
    ) -> dict:
        """Send a generic attachment (image, video, audio, file)."""
        if self._client is None:
            return {"success": False, "error": "Meta API error: httpx not available"}

        body = {
            "recipient": {"id": recipient_id},
            "message": {
                "attachment": {
                    "type": attachment_type,
                    "payload": {"url": url, "is_reusable": False},
                }
            },
        }
        return await self._post_messages(page_id, body)

    async def close(self) -> None:
        """Close the HTTP client only if we created it."""
        if self._own_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    # ── Internal helpers ─────────────────────────────────────────────────────

    async def _post_messages(self, page_id: str, body: dict) -> dict:
        """POST to the Graph API messages endpoint and translate the result."""
        url = f"{GRAPH_API_BASE}/{self._api_version}/{page_id}/messages"
        params = {"access_token": self._page_access_token}

        try:
            response = await self._client.post(url, params=params, json=body)
        except httpx.RequestError as exc:
            logger.warning("Meta Graph API request failed: %s", exc)
            return {"success": False, "error": f"Meta API error: {exc}"}
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("Unexpected Meta Graph API error: %s", exc)
            return {"success": False, "error": f"Meta API error: {exc}"}

        return self._handle_response(response)

    def _handle_response(self, response: httpx.Response) -> dict:
        try:
            data = response.json()
        except Exception:
            data = {}

        if response.is_success and "error" not in data:
            return {"success": True, "message_id": data.get("message_id")}

        error = data.get("error", {}) if isinstance(data, dict) else {}
        return self._translate_error(response.status_code, error)

    def _translate_error(
        self,
        status_code: int,
        error: dict,
    ) -> dict:
        message = error.get("message") if isinstance(error, dict) else None
        code = error.get("code") if isinstance(error, dict) else None
        error_message = message or "Unknown Meta API error"

        # Map known Meta error codes / HTTP statuses.
        if status_code == 401 or code == 190:
            return {
                "success": False,
                "error": "Invalid or expired access token. Run 'meta auth login' to re-authorize.",
            }
        if status_code == 403 or code == 200:
            return {
                "success": False,
                "error": "Permission denied. Check that your app has the required permissions and Page tasks.",
            }
        if status_code == 429 or code == 613:
            return {
                "success": False,
                "error": "Rate limit exceeded. Please retry after a moment.",
            }
        if code == 1545041:
            return {
                "success": False,
                "error": "24-hour messaging window has expired. Use HUMAN_AGENT tag or wait for the customer to message again.",
            }

        return {"success": False, "error": f"Meta API error: {error_message}"}


# ── Text chunking helpers ────────────────────────────────────────────────────


def _chunk_text(text: str, limit: int) -> list[str]:
    """Split ``text`` into chunks no larger than ``limit``.

    Tries to preserve whole markdown code fences if a block fits by itself.
    Otherwise falls back to word-boundary splitting.
    """
    if len(text) <= limit:
        return [text]

    code_block_re = re.compile(r"```[^`\n]*\n?[\s\S]*?```")
    blocks = list(code_block_re.finditer(text))

    if not blocks:
        return _chunk_words(text, limit)

    chunks: list[str] = []
    current_parts: list[str] = []
    current_len = 0
    prev_end = 0

    def flush() -> None:
        nonlocal current_parts, current_len
        if current_parts:
            chunks.append("".join(current_parts))
            current_parts = []
            current_len = 0

    def add_fragment(fragment: str) -> None:
        nonlocal current_parts, current_len
        if current_len + len(fragment) <= limit:
            current_parts.append(fragment)
            current_len += len(fragment)
        else:
            flush()
            current_parts.append(fragment)
            current_len = len(fragment)

    for block in blocks:
        leading = text[prev_end : block.start()]
        if leading:
            for piece in _chunk_words(leading, limit):
                add_fragment(piece)

        block_str = block.group(0)
        if len(block_str) <= limit:
            # Keep an entire code block in one chunk if possible.
            add_fragment(block_str)
        else:
            # Block itself is too large; split by words as a fallback.
            for piece in _chunk_words(block_str, limit):
                add_fragment(piece)

        prev_end = block.end()

    trailing = text[prev_end:]
    if trailing:
        for piece in _chunk_words(trailing, limit):
            add_fragment(piece)

    flush()
    return chunks


def _chunk_words(text: str, limit: int) -> list[str]:
    """Split ``text`` at whitespace, never breaking words."""
    if len(text) <= limit:
        return [text] if text else []

    parts = re.split(r"(\s+)", text)
    chunks: list[str] = []
    current = ""

    for part in parts:
        if not part:
            continue

        if len(part) > limit:
            # A single token (or whitespace run) is larger than the limit.
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(_split_chunk(part, limit))
            continue

        if len(current) + len(part) <= limit:
            current += part
        else:
            if current:
                chunks.append(current)
            current = part

    if current:
        chunks.append(current)

    return chunks


def _split_chunk(token: str, limit: int) -> list[str]:
    """Hard-split a single over-limit token into fixed-size pieces."""
    return [token[i : i + limit] for i in range(0, len(token), limit)]
