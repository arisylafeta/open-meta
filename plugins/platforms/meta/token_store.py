"""
Token persistence layer for the Meta platform adapter.

Keeps tenant and page configuration in memory (seeded from the Hermes
``PlatformConfig.extra`` dict) while allowing page tokens to be persisted
to ``~/.hermes/auth.json`` under the ``meta`` key.

This module intentionally avoids importing heavy platform dependencies so
it can be used by the adapter, standalone sender, and future OAuth CLI tools.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional, Protocol

try:
    from hermes_constants import get_hermes_home
except Exception:  # pragma: no cover - defensive import
    get_hermes_home = None  # type: ignore[assignment]

from .types import MetaChannel, MetaPageConfig, MetaTenantConfig

logger = logging.getLogger(__name__)


class MetaTokenProvider(Protocol):
    """Async token source contract used by the adapter in production.

    Implementations can fetch secrets from environment variables, secure
    key stores, or credential-pool managers without coupling the adapter
    to a specific back-end.
    """

    async def get_app_secret(self) -> str: ...

    async def get_verify_token(self) -> str: ...

    async def get_page_token(self, tenant_id: str, page_id: str) -> str: ...

    async def put_page_token(self, tenant_id: str, page_id: str, token: str) -> None: ...


class MetaTokenStore:
    """In-memory token store with optional persistence to auth.json.

    The adapter treats this as both the source of page tokens and the
    source of webhook/secret values.  When ``put_page_token`` is called,
    the new token is written immediately to disk so the gateway can
    survive restarts without re-running OAuth.
    """

    def __init__(
        self,
        app_secret: str,
        verify_token: str,
        tenant_configs: dict[str, MetaTenantConfig],
    ):
        self._app_secret: str = app_secret
        self._verify_token: str = verify_token
        self._tenant_configs: dict[str, MetaTenantConfig] = dict(tenant_configs)

    # ------------------------------------------------------------------
    # Internal: auth.json persistence
    # ------------------------------------------------------------------

    def _auth_json_path(self) -> Path:
        """Resolve ``~/.hermes/auth.json`` honouring Hermes profile overrides."""
        try:
            if get_hermes_home is not None:
                return Path(get_hermes_home()) / "auth.json"
        except Exception:
            pass
        return Path(os.path.expanduser("~/.hermes")) / "auth.json"

    def _load_auth(self) -> Dict[str, Any]:
        path = self._auth_json_path()
        if not path.exists():
            return {}
        try:
            with path.open("r", encoding="utf-8") as fh:
                return json.load(fh) or {}
        except (OSError, json.JSONDecodeError) as e:
            logger.warning("meta: could not read %s: %s", path, e)
            return {}

    def _save_auth(self, data: Dict[str, Any]) -> None:
        path = self._auth_json_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(path)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_page_config(self, tenant_id: str, page_id: str) -> Optional[MetaPageConfig]:
        """Return the configuration for a specific tenant + page, if any."""
        tenant = self._tenant_configs.get(tenant_id)
        if tenant is None:
            return None
        return tenant.pages.get(page_id)

    def get_page_token(self, tenant_id: str, page_id: str) -> str:
        """Return the Page Access Token for ``page_id`` under ``tenant_id``.

        Raises ``KeyError`` when the page/token is missing so callers can
        fail loudly instead of sending requests with blank credentials.
        """
        page = self.get_page_config(tenant_id, page_id)
        if page is None or not page.page_access_token:
            raise KeyError(f"No page token configured for tenant={tenant_id} page={page_id}")
        return page.page_access_token

    def get_app_secret(self) -> str:
        """Return the Facebook App Secret used for webhook HMAC validation."""
        return self._app_secret

    def get_verify_token(self) -> str:
        """Return the webhook verify-token shared secret."""
        return self._verify_token

    def put_page_token(self, tenant_id: str, page_id: str, token: str) -> None:
        """Store or update a page token in memory and on disk.

        The persisted shape under ``auth.json`` is::

            {
              "meta": {
                "tenants": {
                  "<tenant_id>": {
                    "pages": {
                      "<page_id>": {
                        "page_access_token": "..."
                      }
                    }
                  }
                }
              }
            }
        """
        # Ensure tenant exists in memory
        tenant = self._tenant_configs.get(tenant_id)
        if tenant is None:
            tenant = MetaTenantConfig(tenant_id=tenant_id)
            self._tenant_configs[tenant_id] = tenant

        # Ensure page exists in memory
        page = tenant.pages.get(page_id)
        if page is None:
            page = MetaPageConfig(page_id=page_id, page_access_token=token)
            tenant.pages[page_id] = page
        else:
            page.page_access_token = token

        # Persist to auth.json
        auth = self._load_auth()
        meta = auth.setdefault("meta", {})
        tenants = meta.setdefault("tenants", {})
        tenant_data = tenants.setdefault(tenant_id, {})
        pages = tenant_data.setdefault("pages", {})
        page_entry = pages.setdefault(page_id, {})
        page_entry["page_access_token"] = token

        self._save_auth(auth)
        logger.info("meta: persisted page token for tenant=%s page=%s", tenant_id, page_id)

    def get_all_pages(self, tenant_id: str) -> dict[str, MetaPageConfig]:
        """Return all page configurations for a tenant."""
        tenant = self._tenant_configs.get(tenant_id)
        if tenant is None:
            return {}
        return dict(tenant.pages)

    def get_tenant(self, tenant_id: str) -> Optional[MetaTenantConfig]:
        """Return the tenant configuration, if present."""
        return self._tenant_configs.get(tenant_id)

    def hydrate_from_auth(self) -> None:
        """Merge persisted ``meta`` tokens from auth.json into memory.

        Called automatically by consumers that want disk tokens to override
        any initially empty page_access_token values.
        """
        auth = self._load_auth()
        meta = auth.get("meta", {})
        for tenant_id, tenant_blob in meta.get("tenants", {}).items():
            if not isinstance(tenant_blob, dict):
                continue
            tenant = self._tenant_configs.get(tenant_id)
            if tenant is None:
                tenant = MetaTenantConfig(tenant_id=tenant_id)
                self._tenant_configs[tenant_id] = tenant

            pages_blob = tenant_blob.get("pages", {})
            if not isinstance(pages_blob, dict):
                continue
            for page_id, page_blob in pages_blob.items():
                if not isinstance(page_blob, dict):
                    continue
                token = page_blob.get("page_access_token", "")
                if not token:
                    continue
                page = tenant.pages.get(page_id)
                if page is None:
                    page = MetaPageConfig(
                        page_id=page_id,
                        page_access_token=token,
                        instagram_business_account_id=page_blob.get(
                            "instagram_business_account_id", ""
                        ),
                        enabled_channels=[
                            MetaChannel(c)
                            for c in page_blob.get("enabled_channels", ["messenger"])
                            if c in {ch.value for ch in MetaChannel}
                        ] or [MetaChannel.MESSENGER],
                    )
                    tenant.pages[page_id] = page
                elif not page.page_access_token:
                    page.page_access_token = token
