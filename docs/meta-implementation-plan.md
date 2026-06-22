# Hermes Meta CLI — Implementation Plan

**Status:** Final  
**Date:** 2026-06-22  
**Synthesizes:** meta-research.md, repo-analysis.md, meta-architecture.md, meta-cli-ux.md

---

## 1. PRD Summary

### Product
Hermes Meta CLI + Channel Adapter — lets a developer or business operator connect Meta assets (Facebook Messenger, Instagram DMs) to Hermes via OAuth and webhooks. Hermes is an AI receptionist/operations agent for businesses (hotels).

### Core Capabilities
1. Facebook Messenger Page messages (receive + reply)
2. Instagram Business/Creator account DMs (receive + reply)
3. OAuth login (Facebook Login for Business)
4. Asset discovery (businesses, pages, Instagram accounts, messenger-capable pages)
5. Webhook endpoint registration + verification
6. Secure token storage (local dev + production extension point)
7. Message normalization into Hermes' existing channel/message/conversation model
8. Sending replies through Meta Graph API
9. Local developer testing (ngrok tunnel, test users)
10. Production deployment path

### Non-Goals
- Meta Ads management, campaign creation
- Facebook/Instagram comments
- Lead ads, public posting
- (These are future extension points, not MVP)

### Architecture Decision
- **One adapter:** `MetaAdapter` (not separate Messenger/Instagram adapters)
- **One platform enum:** `Platform.META` (dynamic plugin member via `_missing_()`)
- **Structured chat_id:** `meta:{tenant_id}:{page_id}:{channel}:{sender_id}`
- **Plugin path** (not built-in) — following `plugins/platforms/` pattern with `platform_registry.py` hooks. This eliminates most core file edits (config.py, run.py, prompt_builder.py, toolsets.py, cron/scheduler.py, status.py, gateway.py). The plugin system auto-handles adapter creation, config parsing, auth, cron, send routing, prompt hints, status, and setup.
- **SQLite dedup** — durable idempotency store under `~/.hermes/meta/` (not in-memory only)
- **Async webhook processing** — return 200 within 5 seconds, process agent work asynchronously

---

## 2. Implementation Phases

### Phase 1: Types + Plugin Skeleton (Fixer 1)
**Dependencies:** None  
**Files to create:**
- `plugins/platforms/meta/__init__.py` — Plugin entry point with `register(ctx)`
- `plugins/platforms/meta/adapter.py` — Main `MetaAdapter` class (skeleton)
- `plugins/platforms/meta/types.py` — MetaChannel enum, MetaAddress dataclass, normalized types
- `plugins/platforms/meta/plugin.yaml` — Plugin metadata, env vars, hooks

**Deliverables:**
- `MetaChannel` enum (MESSENGER, INSTAGRAM)
- `MetaAddress` dataclass for structured chat_id parsing/building
- `MetaAdapter(BasePlatformAdapter)` skeleton with `connect()`, `disconnect()`, `send()`, `send_typing()`, `get_chat_info()`
- `check_meta_requirements()` function
- `register(ctx)` entry point calling `ctx.register_platform()`
- Plugin YAML with `env_enablement_fn`, `apply_yaml_config_fn`, `cron_deliver_env_var`, `standalone_sender_fn` hooks
- Platform.META auto-registered via dynamic `_missing_()` enum

### Phase 2: OAuth + Token Store (Fixer 2)
**Dependencies:** Phase 1  
**Files to create:**
- `plugins/platforms/meta/oauth.py` — OAuth flow, token exchange, asset discovery
- `plugins/platforms/meta/token_store.py` — Token storage, retrieval, multi-tenant

**Deliverables:**
- `MetaOAuth` class: `get_oauth_url()`, `exchange_code()`, `get_long_lived_token()`, `get_pages()`, `get_instagram_accounts()`
- `MetaTokenStore` class: `get_page_token()`, `put_page_token()`, `get_app_secret()`, `get_verify_token()`
- Local dev: env var-based token storage (`~/.hermes/.env` + `~/.hermes/auth.json`)
- Production extension: `MetaTokenProvider` Protocol
- Token expiry tracking and refresh logic

### Phase 3: Webhooks (Fixer 3)
**Dependencies:** Phase 1, Phase 2  
**Files to create:**
- `plugins/platforms/meta/webhooks.py` — Webhook server, verification, signature validation, parsers
- `plugins/platforms/meta/dedup.py` — SQLite-based idempotency store

**Deliverables:**
- `MetaWebhookServer` class: `handle_get()`, `handle_post()`
- `_verify_signature()` — HMAC SHA256 with constant-time comparison
- `_parse_messenger_event()` — Parse Messenger webhook payload → MessageEvent
- `_parse_instagram_event()` — Parse Instagram webhook payload → MessageEvent
- `_dedup_message()` — Durable idempotency by `message.mid` (SQLite table `meta_processed_messages`)
- Echo filtering (skip messages from the Page itself)
- **Async dispatch** — return 200 within 5 seconds, enqueue for agent processing
- Test fixtures: `tests/fixtures/meta_webhook_messenger.json`, `tests/fixtures/meta_webhook_instagram.json`

### Phase 4: Send/Reply API (Fixer 4)
**Dependencies:** Phase 1, Phase 2  
**Files to create:**
- `plugins/platforms/meta/send.py` — Graph API send client

**Deliverables:**
- `MetaSendClient` class: `send_text()`, `send_image()`, `send_typing()`
- Message chunking (Instagram 1000 char limit, Messenger 2000 char limit)
- 24-hour window awareness: `messaging_type` selection (RESPONSE, UPDATE, MESSAGE_TAG)
- `HUMAN_AGENT` tag support for outside-window replies
- Per-conversation `last_customer_message_at` persistence (SQLite) for window tracking
- Error handling: rate limits (613), invalid token (190), messaging window closed (1545041)
- `standalone_sender_fn` for cron delivery (registered via plugin hook)

### Phase 5: Complete Adapter + Integration (Fixer 5)
**Dependencies:** Phase 1-4  
**Files to edit (minimal — plugin hooks handle most):**
- `tools/send_message_tool.py` — Add `"meta": Platform.META` to platform_map, add Meta target example to description
- `tools/cronjob_tools.py` — Add `meta` to deliver parameter description
- `agent/redact.py` — Add Meta token (`EAA...`) and PSID/IGSID redaction patterns
- `pyproject.toml` — Add `hermes-meta` console_scripts entry point (NOT setup.py)

**Plugin hook handles automatically (no core edits needed):**
- ~~`gateway/config.py`~~ — Plugin `env_enablement_fn` + `apply_yaml_config_fn` hooks
- ~~`gateway/run.py`~~ — Plugin registry auto-creates adapter
- ~~`agent/prompt_builder.py`~~ — Plugin provides platform hint
- ~~`toolsets.py`~~ — Plugin auto-registers toolset
- ~~`cron/scheduler.py`~~ — Plugin `cron_deliver_env_var` hook
- ~~`hermes_cli/status.py`~~ — Plugin auto-populates status
- ~~`hermes_cli/gateway.py`~~ — Plugin auto-populates setup wizard
- ~~`gateway/channel_directory.py`~~ — Auto-discovers via Platform enum

**Deliverables:**
- Complete `MetaAdapter` with all methods wired
- Structured chat_id parsing: `meta:{tenant_id}:{page_id}:{channel}:{sender_id}`
- Token resolution from chat_id → correct Page Access Token
- Webhook server lifecycle management
- Fail-closed outbound send (wrong-account protection)

### Phase 6: CLI (Fixer 6)
**Dependencies:** Phase 2, 3, 4 (library functions)  
**Files to create:**
- `hermes_cli/meta_cli.py` — Standalone `hermes-meta` CLI entry point (argparse)
- `hermes_cli/meta_commands/__init__.py` — Command package
- `hermes_cli/meta_commands/auth.py` — login, status, logout, refresh
- `hermes_cli/meta_commands/assets.py` — list, inspect
- `hermes_cli/meta_commands/pages.py` — list, connect, disconnect
- `hermes_cli/meta_commands/instagram.py` — list, connect, disconnect
- `hermes_cli/meta_commands/webhooks.py` — verify, register, unregister, status, test
- `hermes_cli/meta_commands/messages.py` — listen, send, history, window
- `hermes_cli/meta_commands/doctor.py` — run diagnostics
- `hermes_cli/meta_commands/tunnel.py` — ngrok tunnel management

**Files to edit:**
- `pyproject.toml` — Add `[project.scripts] hermes-meta = "hermes_cli.meta_cli:main"` (NOT `hermes_cli/main.py` — standalone CLI)

**Deliverables:**
- Full CLI command tree per `meta-cli-ux.md`
- Commands call library functions in `plugins/platforms/meta/`, not contain business logic
- `doctor` command with ✅/❌/⚠️ diagnostics
- Error messages per UX design doc

### Phase 7: MCP / Hermes Integration (Fixer 6, continued)
**Dependencies:** Phase 5  

**Deliverables:**
- Meta conversations automatically appear in MCP `conversations_list` (no code changes — works via sessions.json)
- `messages_send` routes through existing `send_message_tool()` which handles Platform.META
- `channels_list` reads from `channel_directory.json` (auto-populated)
- Verify MCP integration works end-to-end
- No Meta-specific MCP tools needed initially (core MCP already exposes conversations)

### Phase 8: Tests + Docs (Fixer 7)
**Dependencies:** Phase 1-6  
**Files to create:**
- `tests/plugins/test_meta_adapter.py` — Adapter unit tests
- `tests/plugins/test_meta_webhooks.py` — Webhook verification, signature, parsing tests
- `tests/plugins/test_meta_oauth.py` — OAuth helper tests
- `tests/plugins/test_meta_send.py` — Send API payload generation tests
- `tests/plugins/test_meta_cli.py` — CLI command parsing tests
- `tests/fixtures/meta_webhook_messenger.json` — Messenger webhook fixture
- `tests/fixtures/meta_webhook_instagram.json` — Instagram webhook fixture
- `tests/fixtures/meta_oauth_response.json` — OAuth token exchange fixture
- `tests/fixtures/meta_pages_response.json` — Pages list fixture

**Docs to create:**
- `docs/meta-setup.md` — Setup guide
- `docs/meta-local-testing.md` — Local testing with ngrok
- `docs/meta-app-review.md` — App review preparation guide

**Docs to edit (per ADDING_A_PLATFORM.md checklist):**
- `README.md` — Add Meta to platform feature table
- `AGENTS.md` — Add Meta env vars to config section
- `website/docs/user-guide/messaging/meta.md` — NEW full setup guide
- `website/docs/user-guide/messaging/index.md` — Add Meta to architecture diagram
- `website/docs/reference/environment-variables.md` — Add all META_* env vars

---

## 3. Task Dependency Graph

```
Phase 1 (Types)
    ├── Phase 2 (OAuth + Tokens)
    │       ├── Phase 3 (Webhooks)
    │       └── Phase 4 (Send API)
    │               └── Phase 5 (Main Adapter) ← depends on 1-4
    │                       ├── Phase 7 (MCP Integration)
    │                       └── Phase 8 (Tests + Docs)
    └── Phase 6 (CLI) ← depends on 2,3,4 library functions
```

**Parallelization:**
- Phase 2 and Phase 3 can start after Phase 1 (Phase 3 needs Phase 2's token store, but can stub it initially)
- Phase 4 can start after Phase 1 (needs types only)
- Phase 6 (CLI) can start after Phase 2, 3, 4 library functions exist
- Phase 8 (tests) can start after Phase 5

**Recommended execution:**
1. Phase 1 (Types) — sequential, fast
2. Phase 2 + Phase 4 in parallel (both depend only on Phase 1)
3. Phase 3 (Webhooks) — after Phase 2
4. Phase 5 (Main Adapter) — after Phase 2, 3, 4
5. Phase 6 (CLI) — after Phase 2, 3, 4
6. Phase 7 (MCP) — after Phase 5
7. Phase 8 (Tests + Docs) — after Phase 5, 6

---

## 4. Exact Files to Create/Edit

### New Files (25)
| File | Phase | Description |
|------|-------|-------------|
| `plugins/platforms/meta/__init__.py` | 1 | Plugin entry point with `register(ctx)` |
| `plugins/platforms/meta/adapter.py` | 1,5 | Main MetaAdapter class |
| `plugins/platforms/meta/types.py` | 1 | MetaChannel enum, MetaAddress, normalized types |
| `plugins/platforms/meta/plugin.yaml` | 1 | Plugin metadata, env vars, hooks |
| `plugins/platforms/meta/oauth.py` | 2 | OAuth flow, token exchange, asset discovery |
| `plugins/platforms/meta/token_store.py` | 2 | Token storage, multi-tenant |
| `plugins/platforms/meta/webhooks.py` | 3 | Webhook server, verification, parsers |
| `plugins/platforms/meta/dedup.py` | 3 | SQLite-based idempotency store |
| `plugins/platforms/meta/send.py` | 4 | Graph API send client |
| `hermes_cli/meta_cli.py` | 6 | Standalone CLI entry point |
| `hermes_cli/meta_commands/__init__.py` | 6 | Command package |
| `hermes_cli/meta_commands/auth.py` | 6 | Auth commands |
| `hermes_cli/meta_commands/assets.py` | 6 | Asset listing |
| `hermes_cli/meta_commands/pages.py` | 6 | Pages commands |
| `hermes_cli/meta_commands/instagram.py` | 6 | Instagram commands |
| `hermes_cli/meta_commands/webhooks.py` | 6 | Webhook commands |
| `hermes_cli/meta_commands/messages.py` | 6 | Messages commands |
| `hermes_cli/meta_commands/doctor.py` | 6 | Doctor diagnostics |
| `hermes_cli/meta_commands/tunnel.py` | 6 | Tunnel management |
| `tests/plugins/test_meta_adapter.py` | 8 | Adapter tests |
| `tests/plugins/test_meta_webhooks.py` | 8 | Webhook tests |
| `tests/plugins/test_meta_oauth.py` | 8 | OAuth tests |
| `tests/plugins/test_meta_send.py` | 8 | Send API tests |
| `tests/plugins/test_meta_cli.py` | 8 | CLI tests |
| `tests/fixtures/meta_webhook_messenger.json` | 8 | Messenger fixture |

### Files to Edit (6 — minimal core changes)
| File | Phase | Changes |
|------|-------|---------|
| `tools/send_message_tool.py` | 5 | Add `"meta": Platform.META` to platform_map, add Meta target example |
| `tools/cronjob_tools.py` | 5 | Add `meta` to deliver parameter description |
| `agent/redact.py` | 5 | Add Meta token (`EAA...`) and PSID/IGSID redaction patterns |
| `pyproject.toml` | 6 | Add `[project.scripts] hermes-meta = "hermes_cli.meta_cli:main"` |
| `README.md` | 8 | Add Meta to platform feature table |
| `AGENTS.md` | 8 | Add Meta env vars to config section |

---

## 5. Test Plan

### Unit Tests
| Test | What it covers |
|------|----------------|
| `test_meta_types` | MetaAddress parse/format, MetaChannel enum |
| `test_meta_oauth` | OAuth URL generation, code exchange (mocked), long-lived exchange, pages list, IG accounts |
| `test_meta_token_store` | Token storage, retrieval, multi-tenant lookup |
| `test_meta_webhooks_verification` | GET challenge: valid token, invalid token, missing params |
| `test_meta_webhooks_signature` | HMAC validation: valid sig, invalid sig, missing header, wrong secret |
| `test_meta_webhooks_messenger_parse` | Parse Messenger payload → MessageEvent |
| `test_meta_webhooks_instagram_parse` | Parse Instagram payload → MessageEvent |
| `test_meta_webhooks_dedup` | Same mid processed once, different mids both processed |
| `test_meta_webhooks_echo` | Echo messages from Page filtered out |
| `test_meta_send_text` | Send API payload: correct recipient, messaging_type, text |
| `test_meta_send_chunking` | Long text split at IG 1000 char limit, Messenger 2000 limit |
| `test_meta_send_window` | 24h window: RESPONSE type inside, HUMAN_AGENT tag outside |
| `test_meta_send_errors` | Rate limit (613), invalid token (190), window closed (1545041) |
| `test_meta_adapter_connect` | Adapter init, webhook server start/stop |
| `test_meta_adapter_send` | chat_id parsing → correct Page token → Graph API call |
| `test_meta_cli_parsing` | CLI arg parsing for all commands |

### Integration Tests
| Test | What it covers |
|------|----------------|
| `test_meta_e2e_inbound` | Webhook POST → parse → handle_message → session created |
| `test_meta_e2e_outbound` | Agent response → adapter.send() → Graph API call (mocked) |
| `test_meta_mcp` | Meta conversation appears in MCP conversations_list |

### Test Fixtures
- `meta_webhook_messenger.json` — Real Messenger webhook payload shape
- `meta_webhook_instagram.json` — Real Instagram webhook payload shape
- `meta_oauth_response.json` — Token exchange response
- `meta_pages_response.json` — `/me/accounts` response with IG linked

---

## 6. Acceptance Criteria

### Developer Acceptance
1. ✅ Install dependencies (aiohttp, httpx already available)
2. ✅ Configure Meta app credentials (META_APP_ID, META_APP_SECRET, META_VERIFY_TOKEN)
3. ✅ Run OAuth login (`hermes-meta auth login`)
4. ✅ List available Pages and Instagram accounts (`hermes-meta assets list`)
5. ✅ Connect one Page for Messenger (`hermes-meta pages connect <id>`)
6. ✅ Connect one Instagram account for DMs (`hermes-meta instagram connect <id>`)
7. ✅ Start a webhook receiver locally (`hermes gateway start` with meta enabled)
8. ✅ Receive a test inbound message payload (via test webhook or real test user)
9. ✅ Normalize it into Hermes message format (MessageEvent with structured chat_id)
10. ✅ Send a test reply through Meta API client (`hermes-meta messages send`)
11. ✅ Run `doctor` and see actionable diagnostics (`hermes-meta doctor`)

### Business MVP Acceptance
1. ✅ Owner can authorize Meta account via OAuth
2. ✅ Hermes can receive Messenger/Instagram messages
3. ✅ Hermes can reply with hotel-specific instructions
4. ✅ AI can be suspended and staff can reply via Hermes/Meta (Hermes-side suppression, not WhatsApp-dependent)
5. ✅ Logs show every inbound/outbound message
6. ✅ Failure states are visible (doctor, error messages)

---

## 7. Risks and Mitigations

| Risk | Severity | Mitigation |
|------|----------|------------|
| Gateway startup coupling (run.py is 16K+ lines) | High | Minimal changes to run.py — only add to `_create_adapter()` and `_is_user_authorized()` |
| Config bridging bugs | High | Follow exact pattern of whatsapp_cloud config bridging |
| Webhook port conflicts | Medium | Use port 8091 (distinct from WhatsApp Cloud's 8090) |
| Session key collisions | Medium | Structured chat_id with `meta:` prefix prevents collision |
| Token expiration | Medium | Token store tracks expiry; doctor checks token health |
| App Review rejection | High | Build reviewer-friendly test flow; document screencast requirements |
| 24-hour window violations | Medium | Window awareness in send client; HUMAN_AGENT tag fallback |
| Meta API rate limits | Medium | Exponential backoff (pattern exists in Telegram adapter) |

---

## 8. Environment Variables

```bash
# Required
META_APP_ID=                    # Facebook App ID
META_APP_SECRET=                # Facebook App Secret (HMAC key)
META_VERIFY_TOKEN=              # Webhook verification token (random string)

# Single-tenant MVP
META_PAGE_ID=                   # Facebook Page ID
META_PAGE_ACCESS_TOKEN=         # Page Access Token (from /me/accounts)
META_IG_BUSINESS_ACCOUNT_ID=    # Instagram Business Account ID (optional)

# Optional
META_TENANT_ID=default          # Tenant identifier
META_WEBHOOK_HOST=0.0.0.0
META_WEBHOOK_PORT=8091
META_WEBHOOK_PATH=/meta/webhook
META_API_VERSION=v25.0
META_ALLOWED_USERS=             # Comma-separated allowed sender IDs
META_ALLOW_ALL_USERS=false      # Allow all senders
META_HOME_CHANNEL=              # Default channel for cron delivery
```

---

## 9. Config Schema

```yaml
meta:
  enabled: true
  app_id: "${META_APP_ID}"
  app_secret: "${META_APP_SECRET}"
  verify_token: "${META_VERIFY_TOKEN}"
  webhook_host: "0.0.0.0"
  webhook_port: 8091
  webhook_path: "/meta/webhook"
  api_version: "v25.0"
  dm_policy: open
  tenants:
    default:
      pages:
        "123456789":
          name: "Hotel Demo Page"
          page_access_token: "${META_PAGE_ACCESS_TOKEN}"
          instagram_business_account_id: "1784..."
          enabled_channels: ["messenger", "instagram"]
```
