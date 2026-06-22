"""
Meta channel types — shared data structures for the Meta platform adapter.

These types provide a structured way to represent Meta conversations across
both Messenger and Instagram, ensuring tenant/page/channel isolation.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class MetaChannel(str, Enum):
    """Which Meta messaging channel a conversation uses."""

    MESSENGER = "messenger"
    INSTAGRAM = "instagram"

    @classmethod
    def from_sender_context(cls, page_id: str, sender_id: str, is_instagram: bool = False) -> "MetaChannel":
        """Determine channel from webhook context.

        Instagram DMs come through the same ``object: "page"`` webhook as
        Messenger, but the sender ID is an Instagram-scoped ID (IGSID)
        rather than a Page-scoped ID (PSID).  The adapter determines the
        channel by checking whether the page has a linked Instagram
        Business Account and whether the sender ID matches known IGSID
        patterns, or by explicit configuration.
        """
        if is_instagram:
            return cls.INSTAGRAM
        return cls.MESSENGER


@dataclass(frozen=True)
class MetaAddress:
    """
    Structured Meta conversation address.

    Encoded as ``meta:{tenant_id}:{page_id}:{channel}:{sender_id}`` in
    the Hermes ``SessionSource.chat_id`` field.  This guarantees
    isolation across tenants, Pages, channels (Messenger vs Instagram),
    and sender IDs.

    The structured format prevents:
    - Wrong-account replies (token resolved from page_id, not global)
    - Session collisions between Messenger and Instagram
    - Cross-tenant message leakage
    """

    tenant_id: str
    page_id: str
    channel: MetaChannel
    sender_id: str

    @property
    def chat_id(self) -> str:
        """Return the structured chat_id string used in SessionSource."""
        return f"meta:{self.tenant_id}:{self.page_id}:{self.channel.value}:{self.sender_id}"

    @classmethod
    def parse(cls, chat_id: str) -> "MetaAddress":
        """Parse a structured Meta chat_id into its components.

        Expected format: ``meta:{tenant_id}:{page_id}:{channel}:{sender_id}``

        Raises ValueError if the format is invalid.
        """
        parts = chat_id.split(":", 4)
        if len(parts) != 5 or parts[0] != "meta":
            raise ValueError(
                f"Invalid Meta chat_id format: {chat_id!r}. "
                f"Expected: meta:{{tenant_id}}:{{page_id}}:{{channel}}:{{sender_id}}"
            )
        _, tenant_id, page_id, channel_str, sender_id = parts
        try:
            channel = MetaChannel(channel_str)
        except ValueError:
            raise ValueError(
                f"Invalid Meta channel in chat_id: {channel_str!r}. "
                f"Expected one of: {[c.value for c in MetaChannel]}"
            )
        return cls(
            tenant_id=tenant_id,
            page_id=page_id,
            channel=channel,
            sender_id=sender_id,
        )

    @classmethod
    def try_parse(cls, chat_id: str) -> Optional["MetaAddress"]:
        """Like parse() but returns None instead of raising."""
        try:
            return cls.parse(chat_id)
        except (ValueError, TypeError):
            return None

    @staticmethod
    def is_meta_chat_id(chat_id: str) -> bool:
        """Check whether a chat_id is a structured Meta address."""
        return chat_id.startswith("meta:")

    @property
    def idempotency_key_prefix(self) -> str:
        """Prefix for dedup keys: ``meta:{page_id}:{channel}:``."""
        return f"meta:{self.page_id}:{self.channel.value}:"

    def idempotency_key(self, mid: str) -> str:
        """Full dedup key for a specific message: ``meta:{page_id}:{channel}:{mid}``."""
        return f"{self.idempotency_key_prefix}{mid}"


@dataclass
class MetaPageConfig:
    """Configuration for a single Facebook Page (and optional Instagram account)."""

    page_id: str
    name: str = ""
    page_access_token: str = ""
    instagram_business_account_id: str = ""
    enabled_channels: list[MetaChannel] = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.enabled_channels is None:
            self.enabled_channels = [MetaChannel.MESSENGER]

    @property
    def has_instagram(self) -> bool:
        return bool(self.instagram_business_account_id)

    @property
    def instagram_enabled(self) -> bool:
        return self.has_instagram and MetaChannel.INSTAGRAM in self.enabled_channels

    @property
    def messenger_enabled(self) -> bool:
        return MetaChannel.MESSENGER in self.enabled_channels


@dataclass
class MetaTenantConfig:
    """Configuration for a single tenant (business/hotel)."""

    tenant_id: str
    pages: dict[str, MetaPageConfig] = None  # type: ignore[assignment]
    long_lived_user_token: str = ""
    long_lived_token_expires_at: str = ""
    facebook_business_id: str = ""

    def __post_init__(self):
        if self.pages is None:
            self.pages = {}

    def get_page(self, page_id: str) -> Optional[MetaPageConfig]:
        return self.pages.get(page_id)

    def find_page_by_ig(self, ig_account_id: str) -> Optional[MetaPageConfig]:
        """Find the Page linked to a given Instagram Business Account ID."""
        for page in self.pages.values():
            if page.instagram_business_account_id == ig_account_id:
                return page
        return None
