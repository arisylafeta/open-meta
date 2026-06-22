"""
Meta platform adapter for Hermes Agent.

Single adapter handling both Facebook Messenger and Instagram DMs through
Meta's Graph API.  Follows the ``whatsapp_cloud.py`` pattern for webhook
server and Graph API calls.

Architecture:
- Inbound: aiohttp webhook server receiving Meta webhook events
- Outbound: httpx POST to graph.facebook.com/{page_id}/messages
- Auth: Page Access Tokens (generally non-expiring)
- Dedup: SQLite-based idempotency by message.mid
- Multi-tenant: structured chat_id ``meta:{tenant}:{page}:{channel}:{sender}``

Required env vars:
- META_APP_ID
- META_APP_SECRET       (HMAC key for X-Hub-Signature-256)
- META_VERIFY_TOKEN     (hub.verify_token shared secret)

Single-tenant MVP also needs:
- META_PAGE_ID
- META_PAGE_ACCESS_TOKEN

Optional:
- META_IG_BUSINESS_ACCOUNT_ID
- META_TENANT_ID (default: 'default')
- META_WEBHOOK_HOST / META_WEBHOOK_PORT / META_WEBHOOK_PATH
- META_API_VERSION (default: v25.0)
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import time
from typing import Any, Optional

try:
    from aiohttp import web

    AIOHTTP_AVAILABLE = True
except ImportError:
    AIOHTTP_AVAILABLE = False
    web = None  # type: ignore[assignment]

try:
    import httpx

    HTTPX_AVAILABLE = True
except ImportError:
    HTTPX_AVAILABLE = False
    httpx = None  # type: ignore[assignment]

from gateway.config import Platform, PlatformConfig
from gateway.platforms.base import (
    BasePlatformAdapter,
    MessageEvent,
    MessageType,
    SendResult,
)
from gateway.session import SessionSource
from hermes_constants import get_hermes_dir

from .types import MetaAddress, MetaChannel, MetaPageConfig, MetaTenantConfig
from .token_store import MetaTokenStore
from .oauth import MetaOAuth
from .send import MetaSendClient
from .webhooks import MetaWebhookHandler
from .dedup import MetaDedupStore

logger = logging.getLogger(__name__)

DEFAULT_API_VERSION = "v25.0"
DEFAULT_WEBHOOK_HOST = "0.0.0.0"
DEFAULT_WEBHOOK_PORT = 8091
DEFAULT_WEBHOOK_PATH = "/meta/webhook"
GRAPH_API_BASE = "https://graph.facebook.com"

# Meta retries failed webhooks.  We use a durable SQLite store for dedup
# so restarts don't cause duplicate processing.
_DEDUP_DB_PATH = get_hermes_dir("meta", "meta")


def check_meta_requirements() -> bool:
    """Check if Meta platform dependencies are available.

    aiohttp is needed for the webhook server (inbound).
    httpx is needed for Graph API calls (outbound).
    Both ship with hermes-agent's default dependency set.
    """
    return AIOHTTP_AVAILABLE and HTTPX_AVAILABLE


def _env_enablement() -> Optional[dict]:
    """Seed PlatformConfig.extra from env vars before adapter construction.

    This lets ``hermes gateway status`` show Meta as configured even
    before the adapter is instantiated.
    """
    app_id = os.getenv("META_APP_ID", "").strip()
    if not app_id:
        return None

    extra: dict[str, Any] = {
        "app_id": app_id,
        "app_secret": os.getenv("META_APP_SECRET", "").strip(),
        "verify_token": os.getenv("META_VERIFY_TOKEN", "").strip(),
        "api_version": os.getenv("META_API_VERSION", DEFAULT_API_VERSION),
        "webhook_host": os.getenv("META_WEBHOOK_HOST", DEFAULT_WEBHOOK_HOST),
        "webhook_port": int(os.getenv("META_WEBHOOK_PORT", str(DEFAULT_WEBHOOK_PORT))),
        "webhook_path": os.getenv("META_WEBHOOK_PATH", DEFAULT_WEBHOOK_PATH),
        "tenant_id": os.getenv("META_TENANT_ID", "default"),
    }

    page_id = os.getenv("META_PAGE_ID", "").strip()
    page_token = os.getenv("META_PAGE_ACCESS_TOKEN", "").strip()
    if page_id:
        extra["page_id"] = page_id
        extra["page_access_token"] = page_token
        extra["ig_business_account_id"] = os.getenv("META_IG_BUSINESS_ACCOUNT_ID", "").strip()

    return extra


def _apply_yaml_config(yaml_cfg: dict, platform_cfg: dict) -> Optional[dict]:
    """Translate ``meta:`` section in config.yaml into env vars / extra dict.

    Called during ``load_gateway_config()``.  Lets users configure Meta
    via YAML instead of env vars.
    """
    meta_cfg = yaml_cfg.get("meta") if isinstance(yaml_cfg, dict) else None
    if not isinstance(meta_cfg, dict):
        return None

    extra: dict[str, Any] = {}
    env_map = {
        "app_id": "META_APP_ID",
        "app_secret": "META_APP_SECRET",
        "verify_token": "META_VERIFY_TOKEN",
        "api_version": "META_API_VERSION",
        "webhook_host": "META_WEBHOOK_HOST",
        "webhook_path": "META_WEBHOOK_PATH",
        "tenant_id": "META_TENANT_ID",
    }

    for yaml_key, env_var in env_map.items():
        val = meta_cfg.get(yaml_key)
        if val is not None:
            val_str = str(val).strip()
            if val_str:
                extra[yaml_key] = val_str
                # Don't override existing env var (env > YAML precedence)
                if not os.getenv(env_var):
                    os.environ[env_var] = val_str

    # Port needs int conversion
    port = meta_cfg.get("webhook_port")
    if port is not None:
        extra["webhook_port"] = int(port)
        if not os.getenv("META_WEBHOOK_PORT"):
            os.environ["META_WEBHOOK_PORT"] = str(port)

    # Single-tenant page config
    page_id = meta_cfg.get("page_id")
    if page_id:
        extra["page_id"] = str(page_id)
        page_token = meta_cfg.get("page_access_token", "")
        if page_token:
            extra["page_access_token"] = str(page_token)
        ig_id = meta_cfg.get("instagram_business_account_id", "")
        if ig_id:
            extra["ig_business_account_id"] = str(ig_id)

    # Multi-tenant config
    tenants = meta_cfg.get("tenants")
    if isinstance(tenants, dict):
        extra["tenants_yaml"] = tenants

    return extra if extra else None


def _is_connected(config: PlatformConfig) -> bool:
    """Check if Meta platform is configured (has at least app_id)."""
    extra = config.extra or {}
    return bool(extra.get("app_id"))


def _validate_config(config: PlatformConfig) -> bool:
    """Validate that required Meta config is present."""
    extra = config.extra or {}
    app_id = extra.get("app_id", "")
    app_secret = extra.get("app_secret", "")
    return bool(app_id and app_secret)


async def _standalone_send(
    pconfig: Any,
    chat_id: str,
    message: str,
    *,
    thread_id: str | None = None,
    media_files: list | None = None,
    force_document: bool = False,
) -> dict:
    """Send a message without a live gateway adapter (for cron delivery).

    Opens an ephemeral connection, sends, and closes.
    """
    try:
        addr = MetaAddress.parse(chat_id)
    except ValueError as e:
        return {"error": f"Invalid Meta chat_id: {e}"}

    extra = pconfig.extra or {}

    # Try multi-tenant tenant configs first
    page_token = ""
    tenants_yaml = extra.get("tenants_yaml")
    if isinstance(tenants_yaml, dict):
        tenant_cfg = tenants_yaml.get(addr.tenant_id, {})
        if isinstance(tenant_cfg, dict):
            pages = tenant_cfg.get("pages", {})
            if isinstance(pages, dict):
                page_cfg = pages.get(addr.page_id, {})
                if isinstance(page_cfg, dict):
                    page_token = str(page_cfg.get("page_access_token", "")).strip()

    # Fall back to single-tenant config
    if not page_token:
        page_token = str(extra.get("page_access_token", "")).strip()

    # Fall back to env var for single-tenant MVP
    if not page_token:
        page_token = os.getenv("META_PAGE_ACCESS_TOKEN", "")

    if not page_token:
        return {"error": "No Page Access Token configured for standalone send"}

    token_store = MetaTokenStore(
        app_secret=extra.get("app_secret", ""),
        verify_token=extra.get("verify_token", ""),
        tenant_configs={},
    )

    api_version = extra.get("api_version", DEFAULT_API_VERSION)
    send_client = MetaSendClient(
        api_version=api_version,
        page_access_token=page_token,
    )

    result = await send_client.send_text(
        page_id=addr.page_id,
        recipient_id=addr.sender_id,
        text=message,
        channel=addr.channel,
    )
    return result


class MetaAdapter(BasePlatformAdapter):
    """Meta platform adapter — Facebook Messenger + Instagram DMs.

    Uses a single adapter for both channels because:
    - Both use the same Graph API endpoint (/{page_id}/messages)
    - Both use the same webhook payload structure (object: "page")
    - The only difference is recipient ID type (PSID vs IGSID)
    - Instagram has additional constraints (1000 char limit, etc.)
    """

    MAX_MESSAGE_LENGTH = 2000  # Messenger text limit; Instagram is 1000

    def __init__(self, config: PlatformConfig):
        super().__init__(config, Platform.META)
        extra = config.extra or {}

        # App credentials
        self._app_id: str = str(extra.get("app_id", "")).strip()
        self._app_secret: str = str(extra.get("app_secret", "")).strip()
        self._verify_token: str = str(extra.get("verify_token", "")).strip()

        # Graph API
        self._api_version: str = str(extra.get("api_version", DEFAULT_API_VERSION))

        # Webhook server config
        self._webhook_host: str = str(extra.get("webhook_host", DEFAULT_WEBHOOK_HOST))
        self._webhook_port: int = int(extra.get("webhook_port", DEFAULT_WEBHOOK_PORT))
        self._webhook_path: str = extra.get("webhook_path", DEFAULT_WEBHOOK_PATH)
        if not self._webhook_path.startswith("/"):
            self._webhook_path = "/" + self._webhook_path

        # Tenant config
        self._tenant_id: str = str(extra.get("tenant_id", "default")).strip()

        # Token store
        self._token_store = MetaTokenStore(
            app_secret=self._app_secret,
            verify_token=self._verify_token,
            tenant_configs=self._build_tenant_configs(extra),
        )
        if hasattr(self._token_store, "hydrate_from_auth"):
            self._token_store.hydrate_from_auth()

        # OAuth helper
        self._oauth = MetaOAuth(
            app_id=self._app_id,
            app_secret=self._app_secret,
            api_version=self._api_version,
        )

        # Send client (initialized per-page on send)
        self._send_clients: dict[str, MetaSendClient] = {}

        # Dedup store
        self._dedup = MetaDedupStore(_DEDUP_DB_PATH)

        # Webhook handler
        self._webhook_handler = MetaWebhookHandler(
            verify_token=self._verify_token,
            app_secret=self._app_secret,
            token_store=self._token_store,
            dedup_store=self._dedup,
            tenant_id=self._tenant_id,
        )

        # Webhook server
        self._web_runner: Optional[web.AppRunner] = None
        self._web_site: Optional[web.TCPSite] = None

        # HTTP client for Graph API
        self._http_client: Optional[httpx.AsyncClient] = None

    def _build_tenant_configs(self, extra: dict) -> dict[str, MetaTenantConfig]:
        """Build tenant configurations from extra dict / env vars."""
        tenants: dict[str, MetaTenantConfig] = {}

        # Single-tenant from env vars
        page_id = extra.get("page_id") or os.getenv("META_PAGE_ID", "").strip()
        page_token = extra.get("page_access_token") or os.getenv("META_PAGE_ACCESS_TOKEN", "").strip()
        ig_id = extra.get("ig_business_account_id") or os.getenv("META_IG_BUSINESS_ACCOUNT_ID", "").strip()

        if page_id:
            page_config = MetaPageConfig(
                page_id=page_id,
                page_access_token=page_token,
                instagram_business_account_id=ig_id,
                enabled_channels=[MetaChannel.MESSENGER] + (
                    [MetaChannel.INSTAGRAM] if ig_id else []
                ),
            )
            tenant = MetaTenantConfig(tenant_id=self._tenant_id)
            tenant.pages[page_id] = page_config
            tenants[self._tenant_id] = tenant

        # Multi-tenant from YAML
        tenants_yaml = extra.get("tenants_yaml")
        if isinstance(tenants_yaml, dict):
            for tid, tcfg in tenants_yaml.items():
                if not isinstance(tcfg, dict):
                    continue
                tenant = MetaTenantConfig(
                    tenant_id=tid,
                    long_lived_user_token=tcfg.get("long_lived_user_token", ""),
                    facebook_business_id=tcfg.get("facebook_business_id", ""),
                )
                pages = tcfg.get("pages", {})
                if isinstance(pages, dict):
                    for pid, pcfg in pages.items():
                        if not isinstance(pcfg, dict):
                            continue
                        channels = [MetaChannel.MESSENGER]
                        if pcfg.get("instagram_business_account_id"):
                            channels.append(MetaChannel.INSTAGRAM)
                        page = MetaPageConfig(
                            page_id=pid,
                            name=pcfg.get("name", ""),
                            page_access_token=pcfg.get("page_access_token", ""),
                            instagram_business_account_id=pcfg.get("instagram_business_account_id", ""),
                            enabled_channels=channels,
                        )
                        tenant.pages[pid] = page
                tenants[tid] = tenant

        return tenants

    async def connect(self) -> bool:
        """Start the webhook server and initialize HTTP client."""
        if not check_meta_requirements():
            logger.warning("Meta: aiohttp/httpx not available")
            return False

        if not self._app_id or not self._app_secret:
            logger.warning("Meta: META_APP_ID and META_APP_SECRET required")
            return False

        # Initialize HTTP client
        self._http_client = httpx.AsyncClient(timeout=30.0)

        # Wire up message callback so webhooks dispatch to the gateway
        self._webhook_handler.set_message_callback(self.handle_message)

        # Start webhook server
        app = web.Application()
        app.router.add_get(self._webhook_path, self._webhook_handler.handle_get)
        app.router.add_post(self._webhook_path, self._webhook_handler.handle_post)
        app.router.add_get("/meta/health", self._handle_health)

        self._web_runner = web.AppRunner(app)
        await self._web_runner.setup()
        self._web_site = web.TCPSite(
            self._web_runner,
            self._webhook_host,
            self._webhook_port,
        )
        await self._web_site.start()

        logger.info(
            "Meta adapter connected — webhook listening on %s:%d%s",
            self._webhook_host,
            self._webhook_port,
            self._webhook_path,
        )
        return True

    async def disconnect(self) -> None:
        """Stop webhook server and close HTTP client."""
        if self._web_site:
            await self._web_site.stop()
            self._web_site = None
        if self._web_runner:
            await self._web_runner.cleanup()
            self._web_runner = None
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None
        self._dedup.close()
        self._send_clients.clear()
        logger.info("Meta adapter disconnected")

    async def _handle_health(self, request: "web.Request") -> "web.Response":
        """Health check endpoint."""
        return web.json_response({
            "status": "ok",
            "platform": "meta",
            "app_id": self._app_id[:8] + "..." if self._app_id else "",
            "tenant_id": self._tenant_id,
            "pages_connected": len(self._token_store._tenant_configs.get(self._tenant_id, MetaTenantConfig(self._tenant_id)).pages) if self._tenant_id in self._token_store._tenant_configs else 0,
        })

    def _get_send_client(self, tenant_id: str, page_id: str) -> Optional[MetaSendClient]:
        """Get or create a send client for a specific Page."""
        cache_key = f"{tenant_id}:{page_id}"
        if cache_key in self._send_clients:
            return self._send_clients[cache_key]

        # Find the page token
        page_config = self._token_store.get_page_config(tenant_id, page_id)
        if not page_config or not page_config.page_access_token:
            logger.error("No Page Access Token found for tenant_id=%s page_id=%s", tenant_id, page_id)
            return None

        client = MetaSendClient(
            api_version=self._api_version,
            page_access_token=page_config.page_access_token,
            http_client=self._http_client,
        )
        self._send_clients[cache_key] = client
        return client

    async def send(
        self,
        chat_id: str,
        content: str,
        reply_to: str | None = None,
        metadata: dict | None = None,
    ) -> SendResult:
        """Send a text message to a Meta conversation.

        Parses the structured chat_id to determine the correct Page token
        and recipient, then sends via Graph API.
        """
        try:
            addr = MetaAddress.parse(chat_id)
        except ValueError as e:
            logger.error("Invalid Meta chat_id in send(): %s", e)
            return SendResult(success=False, error=f"Invalid chat_id: {e}")

        client = self._get_send_client(addr.tenant_id, addr.page_id)
        if client is None:
            return SendResult(
                success=False,
                error=f"No Page Access Token for page_id={addr.page_id}",
            )

        result = await client.send_text(
            page_id=addr.page_id,
            recipient_id=addr.sender_id,
            text=content,
            channel=addr.channel,
            reply_to_mid=reply_to,
        )

        return SendResult(
            success=result.get("success", False),
            message_id=result.get("message_id"),
            error=result.get("error"),
        )

    async def send_typing(self, chat_id: str, metadata: dict | None = None) -> None:
        """Send a typing indicator to a Meta conversation."""
        try:
            addr = MetaAddress.parse(chat_id)
        except ValueError:
            return

        client = self._get_send_client(addr.tenant_id, addr.page_id)
        if client is None:
            return

        await client.send_typing(addr.page_id, addr.sender_id)

    async def get_chat_info(self, chat_id: str) -> dict:
        """Return metadata about a Meta conversation."""
        addr = MetaAddress.try_parse(chat_id)
        if addr is None:
            return {"name": chat_id, "type": "dm", "chat_id": chat_id}

        page_config = self._token_store.get_page_config(addr.tenant_id, addr.page_id)
        channel_name = "Messenger" if addr.channel == MetaChannel.MESSENGER else "Instagram"
        page_name = page_config.name if page_config else addr.page_id

        return {
            "name": f"{channel_name} — {page_name}",
            "type": "dm",
            "chat_id": chat_id,
            "platform": "meta",
            "channel": addr.channel.value,
            "page_id": addr.page_id,
            "tenant_id": addr.tenant_id,
        }

    def build_source(
        self,
        chat_id: str,
        chat_name: str | None = None,
        chat_type: str = "dm",
        user_id: str | None = None,
        user_name: str | None = None,
        **kwargs,
    ) -> SessionSource:
        """Build a SessionSource for a Meta conversation."""
        return SessionSource(
            platform=Platform.META,
            chat_id=chat_id,
            chat_name=chat_name,
            chat_type=chat_type,
            user_id=user_id,
            user_name=user_name,
            **kwargs,
        )


# ── Plugin entry point ────────────────────────────────────────────────────────

def register(ctx) -> None:
    """Plugin entry point — called by the Hermes plugin system."""
    ctx.register_platform(
        name="meta",
        label="Meta (Messenger + Instagram)",
        adapter_factory=lambda cfg: MetaAdapter(cfg),
        check_fn=check_meta_requirements,
        validate_config=_validate_config,
        is_connected=_is_connected,
        required_env=["META_APP_ID", "META_APP_SECRET", "META_VERIFY_TOKEN"],
        install_hint="aiohttp and httpx are required (included with hermes-agent)",
        # Env-driven auto-configuration
        env_enablement_fn=_env_enablement,
        # YAML config bridge
        apply_yaml_config_fn=_apply_yaml_config,
        # Cron home-channel delivery support
        cron_deliver_env_var="META_HOME_CHANNEL",
        # Out-of-process cron delivery
        standalone_sender_fn=_standalone_send,
        # Auth env vars for _is_user_authorized() integration
        allowed_users_env="META_ALLOWED_USERS",
        allow_all_env="META_ALLOW_ALL_USERS",
        # Meta message limits (Messenger: 2000, Instagram: 1000 — use conservative)
        max_message_length=2000,
        # Display
        emoji="📘",
        allow_update_command=True,
        # LLM guidance
        platform_hint=(
            "You are chatting via Meta (Facebook Messenger or Instagram). "
            "Keep responses concise and professional. Messenger supports "
            "basic text formatting. Instagram has a 1000 character limit "
            "per message. Avoid complex markdown — plain text works best."
        ),
    )
