"""
Meta webhook verification and inbound event parser.

Handles the standard Messenger / Instagram webhook verification challenge
and inbound ``object: "page"`` events, normalizing them into Hermes
``MessageEvent`` objects that the adapter processes asynchronously.
"""

from __future__ import annotations

import asyncio
import hmac
import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional

try:
    from aiohttp import web
except ImportError:  # pragma: no cover - aiohttp may not be installed in all contexts
    web = None  # type: ignore[assignment]

from gateway.config import Platform
from gateway.platforms.base import MessageEvent, MessageType
from gateway.session import SessionSource
from .types import MetaAddress, MetaChannel, MetaPageConfig
from .token_store import MetaTokenStore
from .dedup import MetaDedupStore

logger = logging.getLogger(__name__)

MessageCallback = Callable[[MessageEvent], Awaitable[None]]


class MetaWebhookHandler:
    """Handles Meta webhook verification and inbound messaging events."""

    def __init__(
        self,
        verify_token: str,
        app_secret: str,
        token_store: MetaTokenStore,
        dedup_store: MetaDedupStore,
        tenant_id: str,
    ):
        self._verify_token = verify_token
        self._app_secret = app_secret
        self._token_store = token_store
        self._dedup_store = dedup_store
        self._tenant_id = tenant_id
        self._message_callback: Optional[MessageCallback] = None

    def set_message_callback(self, callback: MessageCallback) -> None:
        """Register the async callback used to dispatch parsed messages."""
        self._message_callback = callback

    # ------------------------------------------------------------------
    # Webhook verification (GET)
    # ------------------------------------------------------------------

    async def handle_get(self, request: "web.Request") -> "web.Response":
        """Respond to Meta's webhook verification challenge."""
        mode = request.query.get("hub.mode", "")
        verify_token = request.query.get("hub.verify_token", "")
        challenge = request.query.get("hub.challenge", "")

        if mode == "subscribe" and verify_token == self._verify_token:
            logger.info("meta: webhook verification succeeded")
            return web.Response(text=challenge, status=200, content_type="text/plain")

        logger.warning("meta: webhook verification failed (mode=%s)", mode)
        return web.Response(status=403)

    # ------------------------------------------------------------------
    # Inbound events (POST)
    # ------------------------------------------------------------------

    async def handle_post(self, request: "web.Request") -> "web.Response":
        """Receive and dispatch inbound Meta webhook events."""
        raw_body = await request.read()
        signature_header = request.headers.get("X-Hub-Signature-256", "")

        if not self._verify_signature(raw_body, signature_header):
            logger.warning("meta: invalid X-Hub-Signature-256")
            return web.Response(status=401)

        try:
            payload = json.loads(raw_body)
        except json.JSONDecodeError as e:
            logger.warning("meta: invalid JSON webhook body: %s", e)
            return web.Response(status=400)

        if payload.get("object") != "page":
            # Meta docs recommend returning 404 for non-page events.
            return web.Response(status=404)

        for entry in payload.get("entry", []):
            page_id = str(entry.get("id", ""))
            if not page_id:
                continue

            # Resolve tenant from page_id
            tenant_id = self._resolve_tenant_id(page_id)
            if tenant_id is None:
                logger.warning("meta: unknown page_id %s", page_id)
                continue

            for item in entry.get("messaging", []):
                await self._process_messaging_item(entry, item, page_id, tenant_id)

        # Return 200 immediately; processing continues asynchronously.
        return web.Response(status=200)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _resolve_tenant_id(self, page_id: str) -> Optional[str]:
        """Find the tenant that owns the given page_id."""
        # Fast path: configured default tenant
        page = self._token_store.get_page_config(self._tenant_id, page_id)
        if page is not None:
            return self._tenant_id

        # Search all tenants
        for tenant_id, tenant in self._token_store._tenant_configs.items():
            if page_id in tenant.pages:
                return tenant_id
        return None

    async def _process_messaging_item(
        self,
        entry: dict,
        item: dict,
        page_id: str,
        tenant_id: str,
    ) -> None:
        """Parse and dispatch a single messaging item."""
        sender_id = str(item.get("sender", {}).get("id", ""))
        if not sender_id:
            return

        # Filter out echoes (messages sent by the Page itself).
        if item.get("message", {}).get("is_echo") is True:
            return
        if sender_id == page_id:
            return

        event = self._parse_messaging_event(entry, item, page_id, tenant_id)
        if event is None:
            return

        channel = event.source.chat_id.split(":")[3] if event.source else "messenger"
        mid = event.message_id or ""

        if mid:
            dedup_key = MetaAddress(
                tenant_id=tenant_id,
                page_id=page_id,
                channel=MetaChannel(channel),
                sender_id=sender_id,
            ).idempotency_key(mid)
        else:
            # Fallback for events without a message.mid (e.g. postbacks).
            # Use event type + sender + timestamp + payload hash so the first
            # no-mid event does not suppress all future no-mid events.
            event_type = "postback" if item.get("postback") else "message"
            timestamp_ms = item.get("timestamp", 0)
            payload = event.text or json.dumps(item, sort_keys=True, default=str)
            payload_hash = hashlib.sha256(
                payload.encode("utf-8")
            ).hexdigest()[:16]
            dedup_key = (
                f"meta:{page_id}:{channel}:"
                f"{event_type}:{sender_id}:{timestamp_ms}:{payload_hash}"
            )

        if not self._dedup_store.check_and_mark(
            dedup_key,
            tenant_id=tenant_id,
            page_id=page_id,
            channel=channel,
            mid=mid,
        ):
            logger.debug("meta: duplicate message skipped %s", dedup_key)
            return

        # Track 24h customer-service window
        if event.timestamp:
            self._dedup_store.update_last_customer_message(
                chat_id=event.source.chat_id,
                tenant_id=tenant_id,
                page_id=page_id,
                channel=channel,
                sender_id=sender_id,
                timestamp=event.timestamp.isoformat(),
            )

        if self._message_callback is not None:
            asyncio.create_task(self._message_callback(event))
        else:
            logger.warning("meta: no message callback registered; dropping event")

    def _parse_messaging_event(
        self,
        entry: dict,
        item: dict,
        page_id: str,
        tenant_id: str,
    ) -> Optional[MessageEvent]:
        """Convert a single Meta messaging item into a Hermes MessageEvent."""
        sender_id = str(item.get("sender", {}).get("id", ""))
        recipient_id = str(item.get("recipient", {}).get("id", ""))
        timestamp_ms = item.get("timestamp", 0)

        if recipient_id and recipient_id != page_id:
            logger.warning(
                "meta: recipient_id %s does not match page_id %s",
                recipient_id,
                page_id,
            )

        # Determine channel (MVP heuristic: Instagram only if page supports it
        # and the sender context hints at Instagram).
        page_config = self._token_store.get_page_config(tenant_id, page_id)
        channel = self._determine_channel(item, page_config)

        session_source = SessionSource(
            platform=Platform.META,
            chat_type="dm",
            chat_id=f"meta:{tenant_id}:{page_id}:{channel.value}:{sender_id}",
            user_id=sender_id,
            message_id=None,
        )

        # Message text / payload handling
        message = item.get("message", {}) or {}
        postback = item.get("postback", {}) or {}
        text = ""
        reply_to_mid = None

        if postback.get("payload"):
            text = str(postback.get("payload", ""))
        elif message.get("quick_reply", {}).get("payload"):
            text = str(message["quick_reply"]["payload"])
        elif message.get("text"):
            text = str(message["text"])

        if message.get("reply_to", {}).get("mid"):
            reply_to_mid = str(message["reply_to"]["mid"])

        mid = str(message.get("mid", "")) if message else ""
        session_source.message_id = mid

        # Attachment handling
        media_urls: list[str] = []
        media_types: list[str] = []
        message_type = MessageType.TEXT

        attachments = message.get("attachments", []) or []
        for attachment in attachments:
            if not isinstance(attachment, dict):
                continue
            att_type = attachment.get("type", "")
            payload = attachment.get("payload", {}) or {}
            url = payload.get("url", "")
            if url:
                media_urls.append(str(url))
                media_types.append(str(att_type))

            # Simple type mapping for the primary message type
            if att_type == "image":
                message_type = MessageType.PHOTO
            elif att_type == "video":
                message_type = MessageType.VIDEO
            elif att_type in ("audio", "voice"):
                message_type = MessageType.AUDIO
            elif att_type == "file":
                message_type = MessageType.DOCUMENT

        # Postbacks that look like slash commands are treated as commands
        if text.startswith("/"):
            message_type = MessageType.COMMAND

        timestamp = datetime.fromtimestamp(
            timestamp_ms / 1000 if timestamp_ms else 0,
            tz=timezone.utc,
        )

        return MessageEvent(
            text=text,
            message_type=message_type,
            source=session_source,
            raw_message=item,
            message_id=mid,
            media_urls=media_urls,
            media_types=media_types,
            reply_to_message_id=reply_to_mid,
            timestamp=timestamp,
        )

    def _determine_channel(
        self,
        item: dict,
        page_config: Optional[MetaPageConfig],
    ) -> MetaChannel:
        """Determine whether this event came from Messenger or Instagram.

        Meta webhooks do not include an explicit channel flag, so we rely on
        heuristics. If uncertain, default to Messenger (safer because
        Messenger has fewer constraints than Instagram).

        A more robust approach would query the Graph API to look up the
        sender ID and determine whether it is an IGSID or PSID.
        """
        if page_config is None:
            return MetaChannel.MESSENGER

        # Instagram-only page
        if page_config.instagram_enabled and not page_config.messenger_enabled:
            return MetaChannel.INSTAGRAM

        # If the page supports both channels and has an Instagram Business
        # Account, inspect the sender ID: Instagram IDs (IGSID) are typically
        # numeric and 15+ digits long, whereas Messenger PSIDs are shorter.
        if page_config.messenger_enabled and page_config.instagram_enabled:
            sender_id = str(item.get("sender", {}).get("id", ""))
            if sender_id.isdigit() and len(sender_id) >= 15:
                return MetaChannel.INSTAGRAM

        return MetaChannel.MESSENGER

    def _verify_signature(self, raw_body: bytes, signature_header: str) -> bool:
        """Verify HMAC SHA256 signature from Meta."""
        if not signature_header or not signature_header.startswith("sha256="):
            return False
        if not self._app_secret:
            logger.warning("meta: app_secret not configured, cannot verify signature")
            return False

        expected = signature_header[7:]  # after "sha256="
        computed = hmac.new(
            self._app_secret.encode("utf-8"),
            raw_body,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(computed, expected)
