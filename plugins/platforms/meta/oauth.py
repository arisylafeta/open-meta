"""
Facebook / Meta OAuth helpers for Messenger and Instagram page tokens.

This module wraps the official Meta Graph API endpoints used during login,
token exchange, page discovery, and webhook subscription management.
"""

from __future__ import annotations

import logging
from typing import Any, Optional
from urllib.parse import urlencode

try:
    import httpx

    HTTPX_AVAILABLE = True
except ImportError:  # pragma: no cover - httpx is a hermes dependency
    HTTPX_AVAILABLE = False
    httpx = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

GRAPH_API_BASE = "https://graph.facebook.com"
FACEBOOK_OAUTH_BASE = "https://www.facebook.com"

DEFAULT_SCOPES = [
    "pages_show_list",
    "pages_manage_metadata",
    "pages_messaging",
    "pages_read_engagement",
    "business_management",
    "instagram_basic",
    "instagram_manage_messages",
]

DEFAULT_WEBHOOK_FIELDS = [
    "messages",
    "messaging_postbacks",
    "message_deliveries",
    "message_reads",
]


class MetaOAuthError(RuntimeError):
    """Raised when a Meta OAuth / Graph API call fails."""

    def __init__(self, message: str, code: Optional[int] = None, raw: Optional[dict] = None):
        super().__init__(message)
        self.code = code
        self.raw = raw or {}


class MetaOAuth:
    """Facebook Login and Graph API token helpers.

    All network methods are async and return parsed JSON dicts.  HTTP and
    Graph-level errors are translated into ``MetaOAuthError`` with
    descriptive messages.
    """

    def __init__(self, app_id: str, app_secret: str, api_version: str = "v25.0"):
        if not HTTPX_AVAILABLE:
            raise RuntimeError("MetaOAuth requires httpx")

        self._app_id = app_id
        self._app_secret = app_secret
        self._api_version = api_version

    # ------------------------------------------------------------------
    # URL builder
    # ------------------------------------------------------------------

    def get_oauth_url(
        self,
        redirect_uri: str,
        state: str = "",
        scopes: list[str] | None = None,
    ) -> str:
        """Build the Facebook Login OAuth dialog URL.

        Args:
            redirect_uri: The exact OAuth redirect URI registered for the app.
            state: Optional CSRF / session state parameter.
            scopes: OAuth scopes to request.  Defaults to a sensible set for
                Messenger + Instagram messaging.
        """
        scopes = scopes or DEFAULT_SCOPES
        params: dict[str, str] = {
            "client_id": self._app_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": ",".join(scopes),
        }
        if state:
            params["state"] = state

        return (
            f"{FACEBOOK_OAUTH_BASE}/{self._api_version}/dialog/oauth?"
            f"{urlencode(params, safe=',')}"
        )

    # ------------------------------------------------------------------
    # Token exchange
    # ------------------------------------------------------------------

    async def exchange_code(self, code: str, redirect_uri: str) -> dict:
        """Exchange an authorization code for a short-lived user token.

        Returns a dict with ``access_token``, ``token_type``, and
        ``expires_in`` on success.
        """
        url = f"{GRAPH_API_BASE}/{self._api_version}/oauth/access_token"
        payload = {
            "client_id": self._app_id,
            "client_secret": self._app_secret,
            "code": code,
            "redirect_uri": redirect_uri,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, data=payload)
            return self._parse_response(response, "exchange_code")

    async def get_long_lived_token(self, short_lived_token: str) -> dict:
        """Exchange a short-lived user token for a long-lived token (~60d)."""
        url = f"{GRAPH_API_BASE}/{self._api_version}/oauth/access_token"
        params = {
            "grant_type": "fb_exchange_token",
            "client_id": self._app_id,
            "client_secret": self._app_secret,
            "fb_exchange_token": short_lived_token,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, params=params)
            return self._parse_response(response, "get_long_lived_token")

    # ------------------------------------------------------------------
    # Page / Instagram discovery
    # ------------------------------------------------------------------

    async def get_pages(self, user_token: str) -> list[dict]:
        """Return the Pages this user manages with linked Instagram info.

        Each returned page dict contains at least ``id``, ``name``, and
        ``access_token``.  If the page has a linked Instagram Business
        Account, ``instagram_business_account.id`` is also present.
        """
        url = f"{GRAPH_API_BASE}/{self._api_version}/me/accounts"
        params = {
            "fields": "id,name,access_token,instagram_business_account",
            "access_token": user_token,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, params=params)
            data = self._parse_response(response, "get_pages")
            return data.get("data", [])

    async def get_page_instagram_account(self, page_token: str, page_id: str) -> dict | None:
        """Return the Instagram Business Account linked to a Page.

        Returns ``{"instagram_business_account": {"id": "..."}}`` or
        ``None`` when the page has no linked Instagram account.
        """
        url = f"{GRAPH_API_BASE}/{self._api_version}/{page_id}"
        params = {
            "fields": "instagram_business_account",
            "access_token": page_token,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, params=params)
            data = self._parse_response(response, "get_page_instagram_account")
            ig = data.get("instagram_business_account")
            if ig and isinstance(ig, dict) and ig.get("id"):
                return {"instagram_business_account": {"id": str(ig["id"])}}
            return None

    # ------------------------------------------------------------------
    # Webhook subscriptions
    # ------------------------------------------------------------------

    async def subscribe_page_to_webhooks(
        self,
        page_id: str,
        page_token: str,
        fields: list[str] | None = None,
    ) -> dict:
        """Subscribe a Page to webhook events.

        Defaults to messaging events required for inbound bot traffic.
        """
        fields = fields or DEFAULT_WEBHOOK_FIELDS
        url = f"{GRAPH_API_BASE}/{self._api_version}/{page_id}/subscribed_apps"
        params = {
            "subscribed_fields": ",".join(fields),
            "access_token": page_token,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(url, params=params)
            return self._parse_response(response, "subscribe_page_to_webhooks")

    async def get_page_subscriptions(self, page_id: str, page_token: str) -> dict:
        """Return current webhook subscriptions for a Page."""
        url = f"{GRAPH_API_BASE}/{self._api_version}/{page_id}/subscribed_apps"
        params = {
            "access_token": page_token,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, params=params)
            return self._parse_response(response, "get_page_subscriptions")

    # ------------------------------------------------------------------
    # Token debugging
    # ------------------------------------------------------------------

    async def debug_token(self, token: str, app_token: str | None = None) -> dict:
        """Inspect a token using Meta's Token Debugger endpoint.

        ``app_token`` defaults to ``{app_id}|{app_secret}`` which is the
        app-scoped token format accepted by Meta.
        """
        app_token = app_token or f"{self._app_id}|{self._app_secret}"
        url = f"{GRAPH_API_BASE}/debug_token"
        params = {
            "input_token": token,
            "access_token": app_token,
        }

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, params=params)
            return self._parse_response(response, "debug_token")

    # ------------------------------------------------------------------
    # Response handling
    # ------------------------------------------------------------------

    def _parse_response(self, response: "httpx.Response", operation: str) -> dict:
        """Validate and parse a Graph API response.

        Meta generally returns 200 OK even for errors, with an ``error``
        object in the JSON body.  Some legacy endpoints may return 4xx/5xx
        HTTP codes instead, so we handle both.
        """
        try:
            data: dict[str, Any] = response.json()
        except Exception as exc:
            raise MetaOAuthError(
                f"{operation} failed: could not parse response ({response.status_code})",
                raw={"status_code": response.status_code, "body": response.text},
            ) from exc

        error = data.get("error")
        if error is not None or response.status_code >= 400:
            code = None
            message = f"{operation} failed"
            if isinstance(error, dict):
                code = error.get("code") or error.get("error_subcode")
                message = error.get("message") or message

            http_status = response.status_code
            detail = self._error_detail(code, http_status, message)
            raise MetaOAuthError(
                detail,
                code=int(code) if code is not None else None,
                raw=data,
            )

        return data

    def _error_detail(self, code: Any, http_status: int, message: str) -> str:
        """Return a human-friendly error string for known Meta error codes."""
        # Meta OAuth / Graph API error code numbers
        try:
            code_int = int(code) if code is not None else None
        except (TypeError, ValueError):
            code_int = None

        if code_int == 190:
            return f"Invalid OAuth access token (190): {message}"
        if code_int == 200:
            return f"Permissions error (200): {message}"
        if code_int == 10:
            return f"Permission not granted for this operation (10): {message}"
        if code_int == 613:
            return (
                f"Meta rate limit hit (613): {message}. "
                "Back off and retry with exponential delays."
            )
        if http_status == 429:
            return f"Rate limited by Meta (HTTP 429): {message}. Retry later."
        if http_status >= 500:
            return f"Meta server error ({http_status}): {message}"
        if http_status >= 400:
            return f"Meta request error ({http_status}): {message}"
        if code_int is not None:
            return f"Meta error {code_int}: {message}"
        return f"Meta request failed: {message}"
