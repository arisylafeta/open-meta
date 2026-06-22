from __future__ import annotations

import pytest

from plugins.platforms.meta.types import (
    MetaAddress,
    MetaChannel,
    MetaPageConfig,
    MetaTenantConfig,
)


class TestMetaChannel:
    def test_enum_values(self):
        assert MetaChannel.MESSENGER == "messenger"
        assert MetaChannel.INSTAGRAM == "instagram"


class TestMetaAddress:
    def test_chat_id_format(self):
        addr = MetaAddress(
            tenant_id="hotel_a",
            page_id="123",
            channel=MetaChannel.MESSENGER,
            sender_id="456",
        )
        assert addr.chat_id == "meta:hotel_a:123:messenger:456"

    def test_parse_valid(self):
        addr = MetaAddress.parse("meta:hotel_a:123:instagram:789")
        assert addr.tenant_id == "hotel_a"
        assert addr.page_id == "123"
        assert addr.channel == MetaChannel.INSTAGRAM
        assert addr.sender_id == "789"

    def test_parse_invalid_format(self):
        with pytest.raises(ValueError):
            MetaAddress.parse("invalid:format")

    def test_parse_invalid_channel(self):
        with pytest.raises(ValueError):
            MetaAddress.parse("meta:tenant:page:whatsapp:sender")

    def test_try_parse_invalid(self):
        assert MetaAddress.try_parse("invalid") is None

    def test_is_meta_chat_id(self):
        assert MetaAddress.is_meta_chat_id("meta:tenant:page:messenger:sender")
        assert not MetaAddress.is_meta_chat_id("whatsapp:123456")

    def test_idempotency_key(self):
        addr = MetaAddress(
            tenant_id="t",
            page_id="p",
            channel=MetaChannel.MESSENGER,
            sender_id="s",
        )
        assert addr.idempotency_key("mid.123") == "meta:p:messenger:mid.123"


class TestMetaPageConfig:
    def test_defaults(self):
        page = MetaPageConfig(page_id="123")
        assert page.messenger_enabled
        assert not page.has_instagram
        assert not page.instagram_enabled

    def test_with_instagram(self):
        page = MetaPageConfig(
            page_id="123",
            instagram_business_account_id="ig_123",
            enabled_channels=[MetaChannel.MESSENGER, MetaChannel.INSTAGRAM],
        )
        assert page.has_instagram
        assert page.instagram_enabled


class TestMetaTenantConfig:
    def test_get_page(self):
        tenant = MetaTenantConfig(tenant_id="t1")
        page = MetaPageConfig(page_id="p1")
        tenant.pages["p1"] = page
        assert tenant.get_page("p1") is page
        assert tenant.get_page("p2") is None

    def test_find_page_by_ig(self):
        tenant = MetaTenantConfig(tenant_id="t1")
        page = MetaPageConfig(
            page_id="p1",
            instagram_business_account_id="ig_123",
        )
        tenant.pages["p1"] = page
        assert tenant.find_page_by_ig("ig_123") is page
        assert tenant.find_page_by_ig("ig_999") is None
