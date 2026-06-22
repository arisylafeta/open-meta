# Hermes Meta Architecture Proposal

**Scope:** Add Meta channel support for Facebook Messenger and Instagram DMs to Hermes Agent.  
**Reference docs:** `/root/docs/meta-research.md`, `/root/docs/repo-analysis.md`  
**Primary recommendation:** implement a single `MetaAdapter` with explicit channel subtype handling.

---

## 1. Architecture Diagram

```text
Customer
  ├─ Facebook Messenger
  └─ Instagram DM
        │
        ▼
Meta Graph Webhooks
  GET /meta/webhook        verification challenge
  POST /meta/webhook       signed events: X-Hub-Signature-256
        │
        ▼
MetaAdapter
  gateway/platforms/meta.py or plugins/platforms/meta/adapter.py
  ├─ Webhook server, based on whatsapp_cloud.py aiohttp pattern
  ├─ Signature verification with App Secret
  ├─ Payload parser for object="page"
  ├─ Tenant/Page resolver
  ├─ Dedup by message.mid
  ├─ MessageEvent normalization
  └─ Graph Send API client
        │
        ▼
BasePlatformAdapter.handle_message(event)
        │
        ▼
GatewayRunner
  gateway/run.py
  ├─ session key via SessionSource
  ├─ SessionStore / SessionEntry
  ├─ authorization checks
  └─ agent execution
        │
        ▼
AIAgent
  run_agent.py
  ├─ prompt/memory/tools
  └─ response generation
        │
        ▼
MetaAdapter.send()
  POST https://graph.facebook.com/v25.0/{page_id}/messages
  token = correct tenant Page Access Token
        │
        ▼
Messenger / Instagram customer
```

---

## 2. Module Boundaries

### `MetaAdapter`

Owns:

- Webhook HTTP server lifecycle.
- Meta webhook verification challenge.
- `X-Hub-Signature-256` validation.
- Parsing Messenger and Instagram webhook payloads.
- Mapping raw events to Hermes `MessageEvent`.
- Sending messages through Graph API `/{page_id}/messages`.
- Selecting correct Page Access Token for outbound messages.
- Applying Meta constraints: 24h window, `HUMAN_AGENT` tag, IG text length limits.
- Deduplicating inbound `message.mid`.

Should follow the existing `whatsapp_cloud.py` pattern because it already implements:

- aiohttp webhook server.
- Graph API calls.
- HMAC verification pattern.
- media upload/send pattern.
- 24h-window-adjacent logic.

### `MetaTokenStore`

Owns:

- Local dev token loading from `~/.hermes/.env` / `~/.hermes/auth.json`.
- Production extension point for vault/database-backed token retrieval.
- Page-token lookup by `tenant_id` and `page_id`.
- Long-lived user-token metadata and refresh schedule.
- Revocation/error tracking.

### `MetaTenantRegistry`

Owns:

- Mapping `page_id -> tenant_id`.
- Mapping `page_id -> page_access_token_ref`.
- Mapping `page_id -> linked Instagram Business Account ID`.
- Optional mapping of `sender_id -> conversation/contact profile`.

### `MetaWebhookRouter`

Owns:

- Validating raw webhook request.
- Splitting `entry[]` and `messaging[]` events.
- Routing each event by `entry.id` / `recipient.id` page ID.
- Dropping unsupported events.
- Returning `200 OK` quickly.

### Hermes Core

Existing core should remain mostly unchanged:

- `BasePlatformAdapter`
- `MessageEvent`
- `SessionSource`
- `SessionEntry`
- `GatewayRunner`
- `send_message_tool`
- MCP server

The Meta adapter should fit this model instead of introducing a parallel conversation system.

---

## 3. One Adapter or Two?

Use **one adapter: `MetaAdapter`**.

Reasoning:

- Messenger and Instagram both send webhook payloads with `object: "page"`.
- Both use `entry[].messaging[]`.
- Both send via the same Graph endpoint:

```text
POST https://graph.facebook.com/v25.0/{page_id}/messages
```

- Difference is mainly recipient ID type:
  - Messenger: PSID.
  - Instagram: IGSID.
- Instagram has additional constraints, but they are policy/capability differences, not transport differences.

Recommended shape:

```python
class MetaAdapter(BasePlatformAdapter):
    platform = Platform.META

    async def connect(self) -> bool: ...
    async def disconnect(self) -> None: ...
    async def send(
        self,
        chat_id: str,
        content: str,
        reply_to: str | None = None,
        metadata: dict | None = None,
    ) -> SendResult: ...
```

Use an internal normalized channel enum:

```python
class MetaChannel(str, Enum):
    MESSENGER = "messenger"
    INSTAGRAM = "instagram"
```

Do **not** create separate Hermes platforms unless there is a strong product need to expose them independently.

Bad option:

```text
Platform.META_MESSENGER
Platform.META_INSTAGRAM
```

This would duplicate almost all code and make token/Page routing harder.

Better option:

```text
Platform.META
SessionSource.chat_id = structured Meta conversation ID
metadata["meta_channel"] = "messenger" | "instagram"
```

---

## 4. Channel Adapter Interface

The existing `BasePlatformAdapter` interface is sufficient for MVP.

Meta should implement:

```python
class MetaAdapter(BasePlatformAdapter):
    async def connect(self) -> bool:
        """Start webhook server and initialize token/tenant registry."""

    async def disconnect(self) -> None:
        """Stop webhook server and close HTTP client."""

    async def send(
        self,
        chat_id: str,
        content: str,
        reply_to: str | None = None,
        metadata: dict | None = None,
    ) -> SendResult:
        """Send text response to Messenger or Instagram through correct Page token."""

    async def send_typing(
        self,
        chat_id: str,
        metadata: dict | None = None,
    ) -> None:
        """Optional sender action. Messenger supports typing indicators; IG support should be checked."""

    async def get_chat_info(self, chat_id: str) -> dict:
        """Return tenant/page/channel/sender metadata."""
```

Recommended internal methods:

```python
async def _handle_webhook_get(request) -> Response: ...

async def _handle_webhook_post(request) -> Response: ...

def _verify_signature(raw_body: bytes, signature_header: str) -> bool: ...

def _parse_messaging_event(entry: dict, item: dict) -> MessageEvent | None: ...

def _make_session_source(
    tenant_id: str,
    page_id: str,
    channel: MetaChannel,
    sender_id: str,
    mid: str,
) -> SessionSource: ...

async def _send_graph_message(
    page_id: str,
    recipient_id: str,
    channel: MetaChannel,
    text: str,
    messaging_type: str = "RESPONSE",
    tag: str | None = None,
) -> SendResult: ...
```

No major base-interface changes are required now.

Potential future addition:

```python
@dataclass
class PlatformAddress:
    platform: Platform
    tenant_id: str | None
    channel: str | None
    account_id: str | None
    chat_id: str
    user_id: str | None
```

But do not introduce this until multiple multi-tenant adapters need it.

---

## 5. Channel-Independent Conversations

Use existing `SessionSource`, but encode enough information to avoid collisions and wrong-account replies.

Recommended mapping:

```python
SessionSource(
    platform=Platform.META,
    chat_type="dm",
    chat_id="meta:{tenant_id}:{page_id}:{channel}:{sender_id}",
    user_id=sender_id,
    chat_name=None,
    user_name=None,
    message_id=mid,
)
```

Session key becomes:

```text
agent:main:meta:dm:meta:{tenant_id}:{page_id}:{channel}:{sender_id}
```

This guarantees isolation across:

- tenants
- Pages
- Messenger vs Instagram
- sender IDs

Do **not** use bare PSID/IGSID as `chat_id`.

### Should Messenger and Instagram be the same conversation?

Default: **No.**

A customer messaging via Messenger and Instagram should be separate Hermes sessions because:

- PSID and IGSID are different identifiers.
- Meta does not provide a reliable cross-channel person identity for this use case.
- Merging would create privacy and correctness risks.
- Wrong-channel replies are operationally dangerous.

Future optional feature:

```text
Contact Identity Layer
  contact_id
    ├─ meta messenger PSID
    ├─ meta instagram IGSID
    ├─ whatsapp phone
    └─ email
```

That layer can provide cross-channel memory, but should not collapse transport sessions.

---

## 6. Inbound Message Deduplication

Use Meta `message.mid` as the canonical dedup key.

Recommended idempotency key:

```text
meta:{page_id}:{channel}:{mid}
```

Set:

```python
MessageEvent.message_id = mid
MessageEvent.platform_update_id = stable_hash("meta:{page_id}:{channel}:{mid}")
```

Because `platform_update_id` is currently optional integer, avoid relying on raw Meta `mid` there unless the type is widened later.

Store processed webhook IDs in one of:

1. Existing message metadata if easy.
2. A small adapter-local SQLite table.
3. Production idempotency store such as Redis/Postgres.

Recommended table:

```sql
CREATE TABLE meta_processed_messages (
  idempotency_key TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  page_id TEXT NOT NULL,
  channel TEXT NOT NULL,
  mid TEXT NOT NULL,
  first_seen_at TEXT NOT NULL
);
```

Behavior:

- If key exists: return 200 and skip processing.
- If key missing: insert before or transactionally with enqueue.
- Use TTL/cleanup after 7-30 days.

Also handle echoes:

- Ignore outbound echoes from the Page itself.
- For Instagram, echoes can appear in `messages`; identify by `sender.id == page_id` or equivalent echo markers.

---

## 7. Token Model

### Token types

| Token | Lifetime | Storage | Use |
|---|---:|---|---|
| Short-lived user token | ~1-2h | Do not persist except transient OAuth flow | Exchange immediately |
| Long-lived user token | ~60d | Secure store | Refresh / re-fetch Pages |
| Page access token | Generally non-expiring until revoked | Secure store | Send messages, subscribe webhooks |
| App Secret | Long-lived | Secret store | Webhook HMAC validation |
| Verify Token | Long-lived random string | Config/secret store | Webhook GET challenge |

### Local development

Use existing Hermes conventions:

```text
~/.hermes/.env
~/.hermes/auth.json
```

Recommended local layout:

```json
{
  "meta": {
    "app_id": "...",
    "app_secret_ref": "env:META_APP_SECRET",
    "verify_token_ref": "env:META_VERIFY_TOKEN",
    "tenants": {
      "hotel-demo": {
        "facebook_business_id": "...",
        "pages": {
          "123456789": {
            "name": "Hotel Demo Page",
            "page_access_token_ref": "env:META_PAGE_TOKEN_HOTEL_DEMO",
            "instagram_business_account_id": "1784...",
            "enabled_channels": ["messenger", "instagram"]
          }
        },
        "long_lived_user_token_ref": "env:META_USER_TOKEN_HOTEL_DEMO",
        "long_lived_user_token_expires_at": "2026-08-20T00:00:00Z"
      }
    }
  }
}
```

Environment fallback for single-tenant MVP:

```bash
META_APP_ID=...
META_APP_SECRET=...
META_VERIFY_TOKEN=...
META_TENANT_ID=default
META_PAGE_ID=...
META_PAGE_ACCESS_TOKEN=...
META_IG_BUSINESS_ACCOUNT_ID=...
```

### Production

Do not store raw tokens in config files.

Introduce a token provider interface:

```python
class MetaTokenProvider(Protocol):
    async def get_app_secret(self) -> str: ...
    async def get_verify_token(self) -> str: ...
    async def get_page_token(self, tenant_id: str, page_id: str) -> str: ...
    async def put_page_token(self, tenant_id: str, page_id: str, token: str) -> None: ...
    async def get_long_lived_user_token(self, tenant_id: str) -> TokenRecord | None: ...
```

Production implementations can use:

- database with encryption at rest,
- cloud KMS,
- HashiCorp Vault,
- Bitwarden integration,
- AWS Secrets Manager / GCP Secret Manager / Azure Key Vault.

---

## 8. Webhook Model

### Verification

GET endpoint:

```text
GET /meta/webhook?hub.mode=subscribe&hub.verify_token=...&hub.challenge=...
```

Logic:

1. Check `hub.mode == "subscribe"`.
2. Compare verify token.
3. Return raw `hub.challenge`.
4. Else return 403.

### POST validation

1. Read raw body bytes.
2. Require `X-Hub-Signature-256`.
3. Compute:

```text
hmac_sha256(app_secret, raw_body)
```

4. Compare against `sha256=<signature>` with constant-time comparison.
5. Parse JSON only after signature verification.
6. Require `object == "page"`.
7. Process each `entry[]`.

### Routing

For each entry:

```text
entry.id = Page ID
```

Use:

```text
page_id -> tenant_id -> token refs / enabled channels
```

If page is unknown:

- return 200 to Meta to avoid retries,
- log security warning,
- do not process.

### Idempotency

For each message:

```text
message.mid -> idempotency key
```

Skip duplicates before calling `handle_message`.

### Response timing

Return 200 within 5 seconds. Prefer:

```text
validate signature -> enqueue/process lightweight -> 200
```

Long agent processing must happen asynchronously.

---

## 9. Event Processing Pipeline

```text
1. Meta POST /meta/webhook

2. MetaAdapter verifies X-Hub-Signature-256

3. Adapter validates payload:
   object == "page"
   entry[].id exists
   messaging[] exists

4. Adapter resolves tenant:
   page_id = entry.id
   tenant = MetaTenantRegistry.resolve(page_id)

5. Adapter determines channel:
   messenger if sender id is PSID / configured Page channel
   instagram if IGSID / IG-specific webhook context / page linked IG config

6. Adapter extracts message:
   mid = message.mid
   text = message.text
   attachments = message.attachments
   timestamp = messaging.timestamp

7. Dedup:
   idempotency_key = meta:{page_id}:{channel}:{mid}

8. Build SessionSource:
   platform = Platform.META
   chat_type = "dm"
   chat_id = meta:{tenant_id}:{page_id}:{channel}:{sender_id}
   user_id = sender_id
   message_id = mid

9. Build MessageEvent:
   text = extracted text
   source = SessionSource
   message_id = mid
   platform_update_id = stable int hash
   raw_message = raw messaging item
   media_urls/media_types = attachments
   timestamp = Meta timestamp

10. Adapter calls:
    await self.handle_message(event)

11. GatewayRunner creates/loads session:
    agent:main:meta:dm:{chat_id}

12. AIAgent generates response.

13. Gateway sends through same adapter:
    adapter.send(chat_id, response, metadata)

14. MetaAdapter parses chat_id:
    tenant_id, page_id, channel, sender_id

15. TokenProvider gets correct Page Access Token.

16. Send:
    POST /v25.0/{page_id}/messages
    recipient.id = sender_id
    messaging_type = RESPONSE
    message.text = response
```

---

## 10. Security Model

### Webhook authenticity

Mandatory:

- Validate `X-Hub-Signature-256`.
- Use App Secret as HMAC key.
- Use constant-time comparison.
- Reject missing/invalid signatures.
- Never parse/process unsigned body.

### Token protection

Local:

- Prefer env refs over raw token JSON.
- File permissions should be user-only.
- Redact `EAAB...`/`EAA...` tokens in logs.
- Add Meta token patterns to existing redaction paths.

Production:

- Encrypt tokens at rest.
- Use vault/KMS.
- Never expose Page tokens to frontend.
- Audit token reads.
- Rotate/revoke on tenant disconnect.

### PII handling

Meta sender IDs are personal identifiers.

Rules:

- Do not log full PSID/IGSID by default.
- Log redacted form:

```text
psid:1234...abcd
```

- Store raw webhook payload only if needed and behind retention policy.
- Keep media URLs short-lived where possible.
- Avoid mixing Messenger and Instagram identity without explicit customer identity resolution.

### Wrong-account protection

Outbound send must never accept only `sender_id`.

It must require or recover:

```text
tenant_id
page_id
channel
sender_id
```

from the session `chat_id` or session metadata.

---

## 11. Multi-Tenant Model

Each business/hotel has:

- its own tenant ID,
- one or more Facebook Pages,
- optional linked Instagram Business Account,
- its own Page Access Token.

Recommended config model:

```yaml
meta:
  enabled: true
  app_id: "${META_APP_ID}"
  app_secret_ref: "env:META_APP_SECRET"
  verify_token_ref: "env:META_VERIFY_TOKEN"
  webhook_host: "0.0.0.0"
  webhook_port: 8091
  tenants:
    hotel_a:
      pages:
        "111111111":
          name: "Hotel A"
          page_access_token_ref: "vault:meta/hotel_a/page_111111111"
          instagram_business_account_id: "1784000001"
          enabled_channels: ["messenger", "instagram"]
    hotel_b:
      pages:
        "222222222":
          name: "Hotel B"
          page_access_token_ref: "vault:meta/hotel_b/page_222222222"
          enabled_channels: ["messenger"]
```

For MVP, support single-tenant env config.

For production, support many tenants through `MetaTenantRegistry`.

### Page-to-tenant mapping

Canonical lookup:

```text
entry.id/page_id -> tenant_id
```

Do not infer tenant from sender ID.

---

## 12. Preventing Wrong-Account Replies

This is critical.

Rules:

1. `chat_id` must include `tenant_id`, `page_id`, `channel`, and `sender_id`.
2. `send()` must parse and validate structured `chat_id`.
3. `send()` must fetch token by `tenant_id + page_id`, never by global default if chat_id includes page.
4. If token/page mismatch occurs, fail closed.
5. Store original inbound `page_id` in session origin metadata.
6. For tool-initiated sends, require full target or resolve through channel directory to full target.

Recommended chat ID format:

```text
meta:{tenant_id}:{page_id}:{channel}:{sender_id}
```

Example:

```text
meta:hotel_a:111111111:messenger:987654321
meta:hotel_a:111111111:instagram:17891234567890
```

Do not allow:

```text
meta:987654321
```

except maybe as a CLI alias that resolves to a full address.

---

## 13. Human Handoff

Meta support should align with existing WhatsApp staff escalation, but add Meta-specific state.

Recommended state machine:

```text
ai_active
  ├─ escalation_requested
  ├─ human_active
  ├─ ai_paused
  └─ resolved -> ai_active
```

For Meta:

- Use Handover Protocol later for passing thread control.
- Use `HUMAN_AGENT` tag for human replies within 7-day window.
- Maintain session flags in `SessionEntry` or session metadata:
  - `suspended = true`
  - `resume_pending = true`
  - `handoff_owner = "human" | "ai"`
  - `handoff_started_at`
  - `last_customer_message_at`

MVP:

- Do not implement full Meta Handover Protocol initially.
- Implement Hermes-side suppression:
  - when escalated, AI stops auto-replying,
  - staff can send through Hermes,
  - staff messages use the correct Page token.

Later:

- Add Meta Handover Protocol support.
- Add Page Inbox / human agent ownership awareness.
- Add App Review material for Human Agent feature if requesting it.

---

## 14. Future Channel Support

The existing `BasePlatformAdapter` is sufficient for Meta MVP.

Do not over-abstract now.

However, the Meta work exposes three reusable concepts that future channels will need:

### 1. Structured conversation address

Current `SessionSource` works, but `chat_id` is carrying too much implicit structure.

Future primitive:

```python
@dataclass
class ConversationAddress:
    platform: str
    tenant_id: str | None
    account_id: str | None
    channel: str | None
    chat_id: str
    user_id: str | None
```

Useful for:

- Telegram bots with multiple bot tokens.
- Email inboxes.
- Booking.com properties.
- Website chat tenants.
- Meta Pages.

### 2. Token provider abstraction

Many future channels need per-tenant credentials.

Add generic:

```python
class CredentialProvider:
    async def get_secret(ref: str) -> str: ...
```

Then Meta can use:

```text
env:
file:
vault:
db:
bitwarden:
```

### 3. Channel-normalized message layer

Do not replace `MessageEvent`; extend around it.

Recommended normalized fields:

```python
@dataclass
class NormalizedMessage:
    platform: Platform
    tenant_id: str | None
    account_id: str | None
    channel: str
    conversation_id: str
    sender_id: str
    platform_message_id: str
    text: str
    attachments: list[Attachment]
    timestamp: datetime
    raw: Any
```

Then adapters convert:

```text
Raw platform payload -> NormalizedMessage -> MessageEvent
```

This is especially useful for Email, Booking.com, website chat, and Meta.

But for MVP, implement this internally in `MetaAdapter`; promote to core only after a second/third adapter needs it.

---

## 15. Recommended Implementation Phases

### Phase 1 — Single-tenant Meta text MVP

Dependencies:

- Meta app in development mode.
- Test Facebook Page.
- Optional linked test Instagram Professional account.

Build:

- `MetaAdapter`.
- Webhook GET verification.
- Webhook POST signature validation.
- Text inbound parsing.
- Text outbound send.
- Single Page token config.
- SessionSource mapping with structured `chat_id`.
- Dedup by `message.mid`.

Do Messenger and Instagram together if test accounts are ready, because code is shared.

### Phase 2 — Multi-tenant-safe addressing

Build before any real customer onboarding:

- `MetaTenantRegistry`.
- `MetaTokenProvider`.
- `page_id -> tenant_id` routing.
- Structured `chat_id` validation.
- Fail-closed outbound send.
- Channel directory entries with full Meta address.

### Phase 3 — OAuth onboarding

Build:

- Facebook Login for Business.
- Code exchange.
- Short-lived to long-lived user token exchange.
- `/me/accounts?fields=id,name,access_token,instagram_business_account`
- Store Page tokens.
- Subscribe Page to webhook:

```text
POST /{page_id}/subscribed_apps?subscribed_fields=messages
```

### Phase 4 — App Review readiness

Build:

- reviewer-friendly test flow,
- connected Pages UI/CLI display,
- logs/diagnostics,
- webhook health checks,
- permissions documentation:
  - `pages_show_list`
  - `pages_manage_metadata`
  - `pages_messaging`
  - `pages_read_engagement`
  - `business_management`
  - `instagram_basic`
  - `instagram_manage_messages`

### Phase 5 — Media and interactions

Build:

- inbound attachments,
- image/document send using `whatsapp_cloud.py` media patterns,
- quick replies / postbacks,
- clarify/approval UI equivalents,
- Instagram 1,000-character chunking,
- Messenger-compatible chunking.

### Phase 6 — Human handoff

Build:

- Hermes-side AI suspension.
- Staff reply path.
- `HUMAN_AGENT` tag support.
- Later: Meta Handover Protocol.

### Phase 7 — Production hardening

Build:

- encrypted token store,
- vault-backed credential provider,
- token health checks,
- revocation handling,
- rate-limit backoff,
- webhook retry monitoring,
- redaction patterns,
- retention policy for PII/media URLs.

---

## Final Architectural Decisions

1. **One adapter:** `MetaAdapter`, not separate Messenger/Instagram adapters.
2. **One Hermes platform:** `Platform.META`.
3. **Do not merge Messenger and Instagram conversations by default.**
4. **Use structured `chat_id`:**

```text
meta:{tenant_id}:{page_id}:{channel}:{sender_id}
```

5. **Dedup inbound messages by:**

```text
meta:{page_id}:{channel}:{message.mid}
```

6. **Outbound replies must resolve token from session Page ID.**
7. **Use existing `BasePlatformAdapter` unchanged for MVP.**
8. **Add token/tenant abstractions before real multi-business production use.**
9. **Treat Meta as the first serious multi-tenant channel and use it to inform future channel abstractions, but do not prematurely rewrite the platform layer.**
