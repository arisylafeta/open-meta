# Hermes Meta CLI — UX Design Document

**Status:** Design Draft  
**Date:** 2026-06-22  
**Scope:** Developer & business owner experience for Facebook Messenger + Instagram channel integration

---

## 1. CLI Command Tree

### Decision: Standalone `hermes-meta` CLI

We use a standalone `hermes-meta` binary rather than `hermes meta ...` subcommands. Rationale:

- **Independence:** Meta onboarding is complex enough to warrant its own tool. Developers shouldn't need the full Hermes gateway running just to set up tokens.
- **Plugin alignment:** The Meta adapter is planned as a plugin (`plugins/platforms/meta/`). A standalone CLI keeps plugin concerns separate from core.
- **Business owner safety:** A dedicated tool signals "this is for Meta setup only" and reduces the chance of accidentally running gateway commands.
- **Future-proofing:** If Meta later requires additional tooling (App Review helpers, screencast recorders), they fit naturally here.

The CLI still writes to the same `~/.hermes/config.yaml` and `~/.hermes/.env` files that the main `hermes` CLI reads. After setup, `hermes gateway start` picks up Meta configuration automatically.

### Full Command Reference

```
hermes-meta
├── auth
│   ├── login [--scopes SCOPE1,SCOPE2,...] [--port PORT] [--no-browser]
│   │           # Start local OAuth server and open browser
│   ├── status [--verbose]
│   │           # Show token health, expiry, granted permissions
│   ├── logout [--yes]
│   │           # Revoke tokens and clear local credentials
│   └── refresh
│               # Exchange short-lived token for long-lived token
│
├── assets
│   ├── list [--type {page,instagram,business}] [--json]
│   │          # List all assets the user has access to
│   └── inspect <asset_id>
│              # Show details for a specific Page or IG account
│
├── pages
│   ├── list [--json]
│   │          # List Facebook Pages managed by the user
│   ├── connect <page_id> [--name ALIAS]
│   │          # Store Page access token and subscribe webhooks
│   └── disconnect <page_id> [--yes]
│              # Unsubscribe webhooks and remove Page token
│
├── instagram
│   ├── list [--json]
│   │          # List Instagram Professional accounts linked to Pages
│   ├── connect <ig_account_id> [--page <page_id>] [--name ALIAS]
│   │          # Link IG account to Meta config (requires linked Page)
│   └── disconnect <ig_account_id> [--yes]
│              # Remove IG account from config
│
├── webhooks
│   ├── verify [--url URL] [--token TOKEN]
│   │            # Test webhook verification challenge locally
│   ├── register <page_id> [--fields FIELDS]
│   │            # Subscribe Page to webhook fields (messages, etc.)
│   ├── unregister <page_id>
│   │            # Unsubscribe Page from webhooks
│   ├── status <page_id>
│   │            # Show current webhook subscriptions for a Page
│   └── test <page_id> [--type {text,image,reaction}] [--to PSID]
│                # Send test webhook event via Graph API test tool
│
├── messages
│   ├── listen [--page <page_id>] [--ig <ig_account_id>] [--tail N]
│   │            # Stream incoming messages to stdout (like tail -f)
│   ├── send --to <psid_or_igsid> --text "Hello" [--page <page_id>]
│   │          # Send a test message
│   ├── history --with <psid_or_igsid> [--page <page_id>] [--limit N]
│   │             # Show recent conversation history
│   └── window --with <psid_or_igsid> [--page <page_id>]
│               # Check 24-hour messaging window status
│
├── tunnel
│   ├── start [--port PORT] [--provider {ngrok,cloudflare,localtunnel}]
│   │           # Start reverse tunnel for local webhook development
│   ├── status
│   │           # Show active tunnel URL
│   └── stop
│               # Stop the tunnel
│
├── doctor
│   └── run [--fix] [--output {text,json,markdown}]
│             # Run full diagnostic suite
│
├── mcp
│   └── start [--transport {stdio,sse}] [--port PORT]
│               # Start MCP server exposing Meta conversations
│
├── config
│   ├── show
│   │          # Display current Meta section of config
│   ├── set <key> <value>
│   │          # Set a config value (e.g., app_id, verify_token)
│   ├── edit
│   │          # Open config in $EDITOR
│   └── wizard
│               # Interactive first-time setup
│
└── setup
    └── check [--fix]
                # Validate Meta App Dashboard configuration remotely
```

### Global Flags

| Flag | Description |
|------|-------------|
| `--version` | Show version and supported Graph API version |
| `--config PATH` | Use custom config file instead of `~/.hermes/config.yaml` |
| `--env PATH` | Use custom env file instead of `~/.hermes/.env` |
| `--verbose, -v` | Show full HTTP request/response traces |
| `--json` | Output JSON instead of human-readable tables |
| `--yes, -y` | Skip confirmation prompts |

---

## 2. Example Happy Path

### Complete Walkthrough: From Install to First Message

**Prerequisites:** Python 3.10+, a Facebook Developer account, a Facebook Page, and optionally an Instagram Professional account linked to that Page.

---

**Step 1: Install the CLI**

```bash
pip install hermes-meta
```

Output:
```
✓ hermes-meta installed (v0.1.0, Graph API v25.0)
✓ Config directory ready at ~/.hermes/
```

---

**Step 2: Run the interactive wizard**

```bash
hermes-meta config wizard
```

Output:
```
Hermes Meta Setup
─────────────────

This wizard helps you connect Facebook Messenger and Instagram
Messaging to your Hermes agent.

Step 1/5: Meta App Credentials

You need a Meta App from https://developers.facebook.com/apps

App ID: 1234567890123456
App Secret: ••••••••••••••••••••••••••••••••

✓ Credentials verified against Graph API

Step 2/5: Webhook Configuration

For local development, you'll need a public HTTPS URL.
We can start an ngrok tunnel automatically when needed.

Webhook verify token (generate one): hmk_vt_aBc3fG9kL2mN7pQr

Step 3/5: OAuth Redirect URI

Add this exact URL to your Meta App Dashboard under
Facebook Login > Settings > Valid OAuth Redirect URIs:

  http://localhost:8765/auth/callback

[Press Enter once you've added it]

✓ Redirect URI registered

Step 4/5: Product Setup

In your Meta App Dashboard, add these products if not present:
  • Messenger
  • Instagram Messaging
  • Facebook Login for Business

[Press Enter once products are added]

Step 5/5: Webhook Subscription

In your Meta App Dashboard:
  1. Go to Messenger > Settings > Webhooks
  2. Add callback URL: (we'll provide this after tunnel start)
  3. Enter verify token: hmk_vt_aBc3fG9kL2mN7pQr
  4. Subscribe to: messages, messaging_postbacks

Configuration saved to ~/.hermes/config.yaml
```

---

**Step 3: Log in with Facebook**

```bash
hermes-meta auth login
```

Output:
```
Starting OAuth flow...
✓ Local server listening on http://localhost:8765
✓ Opening browser for Facebook Login

Waiting for authorization...

✓ Authorization received
✓ Exchanged for short-lived token
✓ Exchanged for long-lived token (expires: 2026-08-21)
✓ Permissions granted:
    ✓ pages_show_list
    ✓ pages_manage_metadata
    ✓ pages_messaging
    ✓ pages_read_engagement
    ✓ business_management
    ✓ instagram_basic
    ✓ instagram_manage_messages

Tokens saved securely.
```

---

**Step 4: List available assets**

```bash
hermes-meta assets list
```

Output:
```
Your Meta Assets
────────────────

Facebook Pages
  ID              Name                    IG Linked    Role
  ──────────────  ──────────────────────  ───────────  ──────────
  98765432109876  Sunset Hotel Official   ✓ @sunsetht  Admin
  11223344556677  Sunset Spa & Wellness   ✗            Admin

Instagram Accounts
  ID              Username      Account Type    Linked Page
  ──────────────  ────────────  ──────────────  ──────────────────
  17841401234567  @sunsetht     Business        Sunset Hotel Official
```

---

**Step 5: Connect the Page for Messenger**

```bash
hermes-meta pages connect 98765432109876 --name sunset-hotel
```

Output:
```
Connecting Page "Sunset Hotel Official"...
✓ Page access token retrieved
✓ Page subscribed to webhooks (messages, messaging_postbacks)
✓ Saved as alias "sunset-hotel"

Messenger is ready.
```

---

**Step 6: Connect the Instagram account**

```bash
hermes-meta instagram connect 17841401234567 --page 98765432109876
```

Output:
```
Connecting Instagram @sunsetht...
✓ Instagram Business account verified
✓ Linked to Page "Sunset Hotel Official"
✓ Page webhooks already subscribed

Instagram Messaging is ready.
```

---

**Step 7: Start the tunnel for local webhook development**

```bash
hermes-meta tunnel start
```

Output:
```
Starting ngrok tunnel...
✓ Tunnel active: https://a1b2-c3d4-e5f6.ngrok-free.app

Add this URL to your Meta App Dashboard:
  Messenger > Settings > Webhooks > Callback URL:
    https://a1b2-c3d4-e5f6.ngrok-free.app/webhook

[Press Enter once configured]

✓ Webhook verification test passed
✓ Webhook subscription confirmed
```

---

**Step 8: Run diagnostics**

```bash
hermes-meta doctor
```

Output:
```
Hermes Meta Diagnostics
───────────────────────

App Configuration
  ✓ META_APP_ID configured
  ✓ META_APP_SECRET configured
  ✓ META_VERIFY_TOKEN configured

Authentication
  ✓ Long-lived user token present
  ✓ Token valid (expires in 59 days)
  ✓ All required permissions granted

Pages
  ✓ Page connected: Sunset Hotel Official (98765432109876)
  ✓ Page access token valid
  ✓ Page subscribed to webhooks

Instagram
  ✓ Instagram account connected: @sunsetht
  ✓ Instagram Business account type confirmed
  ✓ Linked to connected Page

Webhooks
  ✓ Webhook endpoint reachable
  ✓ Signature validation configured
  ⚠ ngrok tunnel active (expected for local dev)

App Mode
  ⚠ App in Development Mode — only test users can interact
    → Submit for App Review to enable real customers

Overall: 9 passed, 1 warning, 0 failed
```

---

**Step 9: Listen for messages**

```bash
hermes-meta messages listen --page sunset-hotel
```

Output:
```
Listening for messages on "Sunset Hotel Official"...
Press Ctrl+C to stop.

[2026-06-22 14:32:01] FROM: 123456789 (PSID)
  "Hi, do you have availability this weekend?"

[2026-06-22 14:32:15] TO: 123456789 (PSID)
  "Hello! Yes, we have rooms available. Would you like me to check
   specific dates for you?"
```

---

**Step 10: Start the Hermes gateway**

With Meta configured, the main Hermes gateway can now use it:

```bash
hermes gateway start
```

The gateway reads the Meta configuration automatically and starts listening for webhook events at the configured endpoint.

---

## 3. Example Failure Paths

### 3.1 No Facebook Page Found

**Trigger:** `hermes-meta assets list` or `hermes-meta pages connect`

**Output:**
```
❌ No Facebook Pages found

You need at least one Facebook Page to use Messenger.

To create a Page:
  1. Go to https://www.facebook.com/pages/create
  2. Choose "Business or Brand"
  3. Fill in your business details
  4. Publish the Page

Once created, run:
  hermes-meta assets list
```

---

### 3.2 No Linked Instagram Account

**Trigger:** `hermes-meta instagram list` or `hermes-meta instagram connect`

**Output:**
```
⚠️  No Instagram accounts linked to your Pages

Your Facebook Page needs a linked Instagram Professional account.

To link an account:
  1. Open Meta Business Suite: https://business.facebook.com/
  2. Select your Page
  3. Go to Settings > Linked Accounts > Instagram
  4. Click "Connect Account" and log in to Instagram
  5. Choose "Business or Creator" account type

Note: Personal Instagram accounts cannot be linked.

Once linked, run:
  hermes-meta assets list
```

---

### 3.3 Wrong Instagram Account Type

**Trigger:** `hermes-meta instagram connect <personal_account_id>`

**Output:**
```
❌ Instagram account is not a Professional account

Account: @sunset_personal
Type: Personal

Instagram Messaging only works with Business or Creator accounts.

To convert your account:
  1. In the Instagram app, go to your profile
  2. Tap the menu (☰) > Settings and privacy
  3. Tap "Account type and tools"
  4. Tap "Switch to professional account"
  5. Choose "Business" or "Creator"
  6. Complete the setup and link to your Facebook Page

Then run:
  hermes-meta instagram connect <account_id>
```

---

### 3.4 Missing Permissions

**Trigger:** Any command that calls the Graph API

**Output:**
```
❌ Missing required permissions

Meta returned error 200: Permissions error

You haven't granted these permissions:
  ✗ instagram_manage_messages

Currently granted:
  ✓ pages_show_list
  ✓ pages_manage_metadata
  ✓ pages_messaging
  ✓ pages_read_engagement
  ✓ business_management
  ✓ instagram_basic

To fix this, re-authorize with the missing permissions:
  hermes-meta auth login --scopes instagram_manage_messages

If this permission requires App Review, you'll need to submit
your app for review before real users can grant it.
```

---

### 3.5 App Not Reviewed (Development Mode)

**Trigger:** Trying to receive webhooks from non-test users

**Output:**
```
⚠️  App is in Development Mode

Your app can only receive messages from people with a role on the app:
  • Administrators
  • Developers
  • Testers

To test with a real customer account, you need Advanced Access.

Next steps:
  1. Record a screencast showing the full login and messaging flow
  2. Go to https://developers.facebook.com/apps/{APP_ID}/app-review/
  3. Request Advanced Access for:
       • pages_messaging
       • instagram_manage_messages
       • business_management
  4. Complete Business Verification
  5. Wait for review approval (typically 1–4 weeks)

For now, add test users in the App Dashboard:
  App Dashboard > Roles > Test Users > Create Test User
```

---

### 3.6 Expired Token

**Trigger:** Any Graph API call

**Output:**
```
❌ Access token has expired

Error 190: Invalid OAuth 2.0 Access Token

Your Facebook access token expired on 2026-06-20.

To re-authorize:
  hermes-meta auth login

This will open a browser to refresh your permissions. If you
run this in a headless environment, use:
  hermes-meta auth login --no-browser
```

---

### 3.7 Webhook Not Subscribed

**Trigger:** `hermes-meta doctor` or `hermes-meta messages listen`

**Output:**
```
❌ Page not subscribed to webhooks

Page: Sunset Hotel Official (98765432109876)

Your Page needs to be subscribed to webhook events before it
can receive messages.

To subscribe:
  hermes-meta webhooks register 98765432109876

This requires:
  • You have Admin or Editor role on the Page
  • The app has pages_manage_metadata permission
  • The app has pages_messaging permission
```

---

### 3.8 Webhook Signature Validation Failed

**Trigger:** Incoming webhook POST with invalid signature

**Output (in gateway logs):**
```
[WARNING] Webhook signature validation failed
  Source IP: 69.171.224.0
  Endpoint: /webhook
  Header: X-Hub-Signature-256: sha256=abc123...

Possible causes:
  1. META_APP_SECRET doesn't match the app secret in Meta Dashboard
  2. Request was modified in transit (proxy, load balancer)
  3. Request is not from Meta (spoof attempt)

To check your configured secret:
  hermes-meta config show | grep app_secret

To update it:
  hermes-meta config set app_secret YOUR_SECRET
```

---

### 3.9 24-Hour Messaging Window Expired

**Trigger:** Trying to send a message outside the 24-hour window without a tag

**Output:**
```
❌ Cannot send message — 24-hour window has expired

Conversation: 123456789 (PSID)
Last customer message: 2026-06-21 10:15:00 (28 hours ago)

Messenger and Instagram require customers to message you first,
or you must use an approved message tag.

Available tags:
  • HUMAN_AGENT — Human agent response (up to 7 days)
  • ACCOUNT_UPDATE — Account change notification
  • CONFIRMED_EVENT_UPDATE — Event reminder
  • POST_PURCHASE_UPDATE — Purchase update

To send with a tag:
  hermes-meta messages send --to 123456789 --text "..." --tag HUMAN_AGENT

Or wait for the customer to send a new message.
```

---

### 3.10 Rate Limit Exceeded

**Trigger:** Graph API returns error 613 or 80006

**Output:**
```
⚠️  Rate limit exceeded

Meta API error 613: Calls to this API have exceeded the rate limit.

Current window resets in: 4 minutes 32 seconds

Your options:
  1. Wait for the rate limit to reset
  2. Reduce message volume or batch operations
  3. Contact Meta to request a higher rate limit for your app

The Hermes gateway will automatically retry with exponential
backoff. No action needed unless this happens frequently.
```

---

### 3.11 ngrok Tunnel Not Running (Local Dev)

**Trigger:** `hermes-meta doctor` on a local development machine

**Output:**
```
❌ No public webhook endpoint reachable

Your webhook callback URL is not publicly accessible:
  Configured: https://a1b2-c3d4-e5f6.ngrok-free.app/webhook
  Status: Connection refused

For local development, start a tunnel:
  hermes-meta tunnel start

For production, update your webhook URL to your production domain:
  hermes-meta config set webhook_url https://yourdomain.com/webhook
```

---

## 4. Onboarding Checklist

### Developer Setup Checklist

```
□ 1. Create Meta App
   Go to https://developers.facebook.com/apps
   Click "Create App" → Select "Business" type
   App name: Hermes Agent (or your product name)

□ 2. Add Messenger Product
   App Dashboard → Add Product → Messenger → Set Up

□ 3. Add Instagram Messaging Product
   App Dashboard → Add Product → Instagram Messaging → Set Up

□ 4. Add Facebook Login for Business
   App Dashboard → Add Product → Facebook Login for Business → Set Up

□ 5. Configure OAuth Redirect URI
   Facebook Login → Settings → Valid OAuth Redirect URIs
   Add: http://localhost:8765/auth/callback
   (or your production domain)

□ 6. Install CLI
   pip install hermes-meta

□ 7. Run setup wizard
   hermes-meta config wizard

□ 8. Configure App credentials
   hermes-meta config set app_id YOUR_APP_ID
   hermes-meta config set app_secret YOUR_APP_SECRET
   hermes-meta config set verify_token YOUR_VERIFY_TOKEN

□ 9. Log in with Facebook
   hermes-meta auth login

□ 10. List available assets
   hermes-meta assets list

□ 11. Connect Facebook Page for Messenger
   hermes-meta pages connect <PAGE_ID> --name <alias>

□ 12. Connect Instagram account (optional)
   hermes-meta instagram connect <IG_ACCOUNT_ID> --page <PAGE_ID>

□ 13. Start tunnel (local dev only)
   hermes-meta tunnel start
   Then add the tunnel URL to Meta App Dashboard webhook settings

□ 14. Register webhooks
   hermes-meta webhooks register <PAGE_ID>

□ 15. Run diagnostics
   hermes-meta doctor

□ 16. Test message flow
   hermes-meta messages listen --page <alias>
   Send a test message to your Page from another account

□ 17. Start Hermes gateway
   hermes gateway start
```

### Business Owner Onboarding Checklist

This is what a hotel owner sees in the Hermes web dashboard, not the CLI:

```
□ 1. Click "Connect Facebook" in Hermes Dashboard
□ 2. Log in to Facebook (if not already logged in)
□ 3. Review and grant permissions:
     • Access your Page and messaging
     • Access your Instagram messages
     • Manage your business assets
□ 4. Select which Page to connect
□ 5. Select which Instagram account to connect (if any)
□ 6. Confirm connection
□ 7. See "Connected" status in dashboard
□ 8. Send test message to verify
```

---

## 5. Diagnostic Strategy

### `hermes-meta doctor` Design

The doctor command runs a comprehensive suite of checks and produces a clear report. Each check returns `PASS`, `FAIL`, or `WARN`. Failed checks include actionable remediation.

#### Check Categories

| Category | Checks |
|----------|--------|
| **Config** | App ID, App Secret, Verify Token, Webhook URL |
| **Auth** | Token presence, token validity, expiry date, permission inventory |
| **Pages** | Page access token validity, webhook subscription status |
| **Instagram** | Account type (Business/Creator), Page linkage, IG token validity |
| **Webhooks** | Endpoint reachability, HTTPS certificate, verification token match, signature validation |
| **App Mode** | Development vs Live, App Review status for required permissions |
| **Network** | ngrok tunnel status (local dev), DNS resolution, TLS handshake |
| **Messaging** | 24-hour window status for recent conversations, rate limit proximity |

#### Example Output: All Clear

```
$ hermes-meta doctor

Hermes Meta Diagnostics
═══════════════════════════════════════════════════════════════

Configuration
  ✓ META_APP_ID              1234567890123456
  ✓ META_APP_SECRET          •••••••••••••••• (masked)
  ✓ META_VERIFY_TOKEN        •••••••••••••••• (masked)
  ✓ META_WEBHOOK_URL         https://api.hermes.dev/webhook

Authentication
  ✓ Long-lived user token    Present
  ✓ Token expiry             2026-08-21 (59 days remaining)
  ✓ Token health             Valid

Permissions Granted
  ✓ pages_show_list
  ✓ pages_manage_metadata
  ✓ pages_messaging
  ✓ pages_read_engagement
  ✓ business_management
  ✓ instagram_basic
  ✓ instagram_manage_messages

Pages
  ✓ sunset-hotel             Sunset Hotel Official
    ✓ Access token           Valid
    ✓ Webhooks subscribed    messages, messaging_postbacks

Instagram
  ✓ @sunsetht                Business account
    ✓ Linked Page            Sunset Hotel Official
    ✓ Page webhooks          Subscribed

Webhooks
  ✓ Endpoint reachable       200 OK in 234ms
  ✓ HTTPS certificate        Valid (Let's Encrypt)
  ✓ Verification token       Matches
  ✓ Signature validation     HMAC-SHA256 verified

App Mode
  ✓ App status               Live
  ✓ App Review               Approved for all messaging permissions
  ✓ Business Verification    Complete

Network
  ✓ DNS resolution           OK
  ✓ TLS handshake            OK

Messaging Health
  ✓ Recent conversations     3 active
  ✓ 24h windows              All open
  ✓ Rate limit usage         12% of hourly quota

═══════════════════════════════════════════════════════════════
Result: 24 passed, 0 warnings, 0 failed
Status: Ready for production
```

#### Example Output: Problems Found

```
$ hermes-meta doctor

Hermes Meta Diagnostics
═══════════════════════════════════════════════════════════════

Configuration
  ✓ META_APP_ID              1234567890123456
  ✓ META_APP_SECRET          •••••••••••••••• (masked)
  ✓ META_VERIFY_TOKEN        •••••••••••••••• (masked)
  ✗ META_WEBHOOK_URL         Not configured
    → Fix: hermes-meta config set webhook_url https://yourdomain.com/webhook

Authentication
  ✓ Long-lived user token    Present
  ⚠ Token expiry             2026-06-25 (3 days remaining)
    → Fix: hermes-meta auth refresh

Permissions Granted
  ✓ pages_show_list
  ✓ pages_manage_metadata
  ✓ pages_messaging
  ✓ pages_read_engagement
  ✓ business_management
  ✓ instagram_basic
  ✗ instagram_manage_messages  Not granted
    → Fix: hermes-meta auth login --scopes instagram_manage_messages

Pages
  ✓ sunset-hotel             Sunset Hotel Official
    ✓ Access token           Valid
    ✗ Webhooks subscribed    Not subscribed
    → Fix: hermes-meta webhooks register 98765432109876

Instagram
  ⚠ No Instagram account connected
    → Fix: hermes-meta instagram connect <IG_ACCOUNT_ID> --page <PAGE_ID>
    (Skip if you only need Messenger)

Webhooks
  ✗ Endpoint reachable       Connection refused
    → Fix: Start your gateway or check your webhook URL
  ✗ Verification token       Cannot test (endpoint unreachable)
  ✗ Signature validation     Cannot test (endpoint unreachable)

App Mode
  ⚠ App status               Development Mode
    → Only test users can interact. Submit for App Review to go live.
    → Fix: https://developers.facebook.com/apps/{APP_ID}/app-review/

Network
  ⚠ ngrok tunnel             Not running
    → Fix: hermes-meta tunnel start
    (Expected for local development)

═══════════════════════════════════════════════════════════════
Result: 10 passed, 4 warnings, 4 failed
Status: Not ready — run the fixes above
```

#### JSON Output Mode

```bash
hermes-meta doctor --output json
```

```json
{
  "summary": {
    "passed": 10,
    "warnings": 4,
    "failed": 4,
    "status": "not_ready"
  },
  "checks": [
    {
      "category": "configuration",
      "name": "webhook_url",
      "status": "failed",
      "message": "META_WEBHOOK_URL not configured",
      "fix": "hermes-meta config set webhook_url https://yourdomain.com/webhook"
    }
  ]
}
```

#### Auto-Fix Mode

```bash
hermes-meta doctor --fix
```

The `--fix` flag attempts automatic remediation for fixable issues:
- Refresh an expiring token
- Re-subscribe a Page to webhooks
- Start an ngrok tunnel
- It **never** auto-fixes credential issues or App Review requirements

---

## 6. Error Copy

### Design Principles for Error Messages

1. **Lead with the problem** — State clearly what went wrong in the first line.
2. **Explain why it matters** — One sentence on the impact.
3. **Give exact steps to fix** — Commands they can copy and paste.
4. **Link to context** — URL to the relevant Meta documentation or dashboard page.
5. **Distinguish user-fixable vs blockers** — Make it obvious when the user can fix it vs when they need to wait for Meta.

### Error Message Catalog

#### No Facebook Page

```
❌ No Facebook Pages found

Messenger requires a Facebook Page. Without one, you can't receive
messages from customers.

Create a Page:
  https://www.facebook.com/pages/create

After creating it, run:
  hermes-meta assets list
```

#### No Linked Instagram Account

```
⚠️  Instagram not linked

Your Facebook Page "Sunset Hotel Official" doesn't have a linked
Instagram Professional account.

To use Instagram Messaging:
  1. Go to Meta Business Suite: https://business.facebook.com/
  2. Select your Page
  3. Settings → Linked Accounts → Instagram → Connect Account
  4. Log in with an Instagram Business or Creator account

Personal accounts won't work. You must convert to Professional first.
```

#### Wrong Instagram Account Type

```
❌ Instagram account is Personal

Account: @sunset_personal
Messenger and Instagram Messaging only support Business and Creator
accounts.

Convert your account:
  1. Instagram app → Profile → Menu (☰)
  2. Settings and privacy → Account type and tools
  3. Switch to professional account → Business

Then link it to your Facebook Page and run:
  hermes-meta instagram connect <ACCOUNT_ID>
```

#### Missing Permissions

```
❌ Missing permissions: instagram_manage_messages

Meta denied the API call because this permission wasn't granted
during login.

Re-authorize to grant it:
  hermes-meta auth login --scopes instagram_manage_messages

If you already granted it but Meta says it's missing, your app may
need Advanced Access (App Review).
```

#### App Not Reviewed

```
⚠️  App in Development Mode

Your app only works for people with a role on it (admins, developers,
testers). Real customers can't send messages yet.

To go live:
  1. Record a screencast of the login and messaging flow
  2. Submit for App Review:
     https://developers.facebook.com/apps/{APP_ID}/app-review/
  3. Request Advanced Access for:
       • pages_messaging
       • instagram_manage_messages
       • business_management
  4. Complete Business Verification

Expected wait: 1–4 weeks.
```

#### Expired Token

```
❌ Access token expired on 2026-06-20

Meta rejected the API call because your token is no longer valid.

Refresh it:
  hermes-meta auth login

If you're running headless (SSH, CI):
  hermes-meta auth login --no-browser

Tokens expire when:
  • The user changes their Facebook password
  • The user revokes the app in Facebook Settings
  • The Page admin removes the app from the Page
```

#### Webhook Not Subscribed

```
❌ Page not subscribed to webhooks

Page: Sunset Hotel Official (98765432109876)

Without a webhook subscription, Meta won't send message events to
your server.

Subscribe now:
  hermes-meta webhooks register 98765432109876

Requirements:
  • You must be an Admin on the Page
  • The app needs pages_manage_metadata permission
```

#### Webhook Signature Validation Failed

```
❌ Invalid webhook signature

Meta signs every webhook with HMAC-SHA256 using your App Secret.
The signature in the request didn't match what we computed.

Check your App Secret:
  hermes-meta config show | grep app_secret

Update it if needed:
  hermes-meta config set app_secret YOUR_APP_SECRET

Make sure this matches exactly what's shown in:
  https://developers.facebook.com/apps/{APP_ID}/settings/basic/

If the secret is correct, the request may not be from Meta.
```

#### 24-Hour Window Expired

```
❌ 24-hour messaging window closed

Conversation: 123456789
Last message from customer: 28 hours ago

Meta only allows replies within 24 hours of the customer's last
message, unless you use an approved message tag.

Send with HUMAN_AGENT tag:
  hermes-meta messages send --to 123456789 --text "..." --tag HUMAN_AGENT

Or wait for the customer to message you first.

Learn more: https://developers.facebook.com/docs/messenger-platform/send-messages/#messaging_types
```

#### Rate Limit Exceeded

```
⚠️  Rate limit hit

Meta API error 613. You've made too many requests in this time window.

Reset in: 4m 32s

The Hermes gateway will retry automatically. If you see this often:
  • Reduce broadcast message volume
  • Contact Meta for a rate limit increase
  • Check for runaway loops in your agent logic
```

#### Page Not Subscribed to App Webhooks

```
❌ Page webhooks missing

Page "Sunset Hotel Official" is connected but not subscribed to any
webhook fields.

Subscribe to message events:
  hermes-meta webhooks register 98765432109876 --fields messages,messaging_postbacks

Check current status:
  hermes-meta webhooks status 98765432109876
```

---

## 7. Command Integration

### How `hermes-meta` Integrates with `hermes`

```
┌─────────────────────────────────────────────────────────────┐
│                     hermes-meta CLI                         │
│  ─────────────────────────────────────────────────────────  │
│  Auth, setup, diagnostics, tunneling, testing               │
│  Writes to: ~/.hermes/config.yaml                           │
│             ~/.hermes/.env                                  │
│             ~/.hermes/meta/ (tokens, state)                 │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼ reads config
┌─────────────────────────────────────────────────────────────┐
│                     hermes gateway start                    │
│  ─────────────────────────────────────────────────────────  │
│  Loads meta section from config.yaml                        │
│  Creates MetaAdapter (plugin or built-in)                   │
│  Starts webhook server on configured port                   │
│  Routes inbound messages to AI agent                        │
└─────────────────────────────────────────────────────────────┘
```

### Config File Integration

The `hermes-meta` CLI writes to the same `~/.hermes/config.yaml` that `hermes` reads:

```yaml
# ~/.hermes/config.yaml

meta:
  enabled: true
  app_id: "1234567890123456"
  app_secret: "${META_APP_SECRET}"  # references .env
  verify_token: "hmk_vt_aBc3fG9kL2mN7pQr"
  webhook_url: "https://api.hermes.dev/webhook"
  webhook_host: "0.0.0.0"
  webhook_port: 8091
  pages:
    sunset-hotel:
      id: "98765432109876"
      name: "Sunset Hotel Official"
      access_token: "${META_PAGE_TOKEN_SUNSET}"
  instagram:
    sunset-ig:
      id: "17841401234567"
      username: "sunsetht"
      linked_page_id: "98765432109876"
  permissions:
    - pages_show_list
    - pages_manage_metadata
    - pages_messaging
    - pages_read_engagement
    - business_management
    - instagram_basic
    - instagram_manage_messages
```

### Environment Variable Bridging

`hermes-meta` supports the same env-var bridging pattern as the rest of Hermes:

```bash
# ~/.hermes/.env
META_APP_ID=1234567890123456
META_APP_SECRET=abc123...
META_VERIFY_TOKEN=hmk_vt_aBc3fG9kL2mN7pQr
META_PAGE_TOKEN_SUNSET=EAA...
META_USER_TOKEN=EAA...
```

These are automatically loaded by `hermes gateway start` via the existing config bridge in `gateway/config.py`.

### Platform Registration

When `hermes gateway start` runs, it:

1. Reads the `meta:` section from `config.yaml`
2. Creates a `MetaAdapter` instance (built-in or plugin)
3. The adapter starts an aiohttp webhook server on `webhook_port`
4. Incoming webhooks are validated, parsed into `MessageEvent`, and routed to the agent
5. The agent's responses are sent back via the Graph API Send endpoint

### MCP Server Integration

```bash
hermes-meta mcp start --transport stdio
```

This exposes Meta conversations as MCP tools:

| Tool | Description |
|------|-------------|
| `meta_conversations_list` | List active Messenger/Instagram conversations |
| `meta_conversation_get` | Get details for one conversation |
| `meta_messages_read` | Read message history |
| `meta_messages_send` | Send a message to a conversation |
| `meta_pages_list` | List connected Pages |
| `meta_ig_accounts_list` | List connected Instagram accounts |

These are separate from the core `mcp_serve.py` tools but follow the same schema. They can be used by Claude Code, Cursor, or other MCP clients to interact with Meta channels directly.

### Status Display Integration

When running `hermes status`, Meta appears alongside other platforms:

```
$ hermes status

Hermes Gateway Status
─────────────────────

Platform    Status    Details
──────────  ────────  ───────────────────────────────
Telegram    ✓ Online  @HermesAgentBot
Discord     ✓ Online  Hermes#1234
WhatsApp    ✓ Online  +1-555-0100
Meta        ✓ Online  Sunset Hotel Official, @sunsetht
Local       ✓ Online  Terminal session

Uptime: 3h 24m
Messages processed: 1,247
```

---

## Appendix A: Business Owner OAuth Flow (Web Dashboard)

This section describes what the non-technical business owner (hotel owner) sees when connecting Meta through the Hermes web dashboard.

### Flow Diagram

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────┐
│ Hermes Dashboard│     │ Facebook Login   │     │ Meta Dashboard  │
│                 │     │ Dialog           │     │ (behind scenes) │
└────────┬────────┘     └────────┬─────────┘     └─────────────────┘
         │                       │
         │ 1. Click "Connect     │
         │    Facebook"          │
         │ ─────────────────────>│
         │                       │
         │                       │ 2. Log in to Facebook
         │                       │    (if not logged in)
         │                       │
         │                       │ 3. Permission screen:
         │                       │    "Hermes Agent would like to:"
         │                       │    • Access your Pages
         │                       │    • Access your Instagram messages
         │                       │    • Manage your business assets
         │                       │
         │                       │ 4. User clicks "Continue"
         │                       │
         │ 5. Redirect back to   │
         │    Hermes with code   │
         │ <─────────────────────│
         │                       │
         │ 6. Hermes exchanges   │
         │    code for tokens    │
         │    (server-side)      │
         │                       │
         │ 7. Show Page picker:  │
         │    "Which Page should │
         │    we connect?"       │
         │    [Sunset Hotel]     │
         │    [Sunset Spa]       │
         │                       │
         │ 8. Show IG picker:    │
         │    "Which Instagram   │
         │    account?"          │
         │    [@sunsetht]        │
         │    [Skip for now]     │
         │                       │
         │ 9. Success screen:    │
         │    "Connected!"       │
         │    Test message button│
```

### Permission Screen Copy

When the business owner sees the Facebook Login dialog, the permissions should be described in plain language:

```
Hermes Agent wants to access:

✓ Your Facebook Pages
  To send and receive Messenger messages as your Page

✓ Your Instagram messages
  To respond to Direct Messages on your Instagram Business account

✓ Your business assets
  To manage connections between your accounts

Hermes will not post to your timeline or access your personal
Facebook profile.
```

### Post-Authorization Feedback

After the business owner authorizes the app, they see:

```
✓ Facebook connected successfully

Connected Page:
  Sunset Hotel Official

Connected Instagram:
  @sunsetht

What happens next:
  • Your AI receptionist can now respond to Messenger and Instagram DMs
  • Messages will appear in your Hermes inbox
  • You can disconnect anytime in Settings

[Send Test Message]  [Go to Inbox]
```

---

## Appendix B: Developer Quick Reference

### Common Commands

```bash
# Full reset
hermes-meta auth logout && hermes-meta config wizard

# Test webhook locally
hermes-meta tunnel start
hermes-meta webhooks verify --url $(hermes-meta tunnel status --json | jq -r .url)/webhook

# Send test message
hermes-meta messages send --to <PSID> --text "Hello from Hermes" --page sunset-hotel

# Check why a message failed
hermes-meta messages window --with <PSID> --page sunset-hotel

# Export config for another machine
hermes-meta config show > meta-config-backup.yaml
```

### Environment-Specific Notes

| Environment | Webhook URL | Tunnel Needed | App Mode |
|-------------|-------------|---------------|----------|
| Local dev | ngrok URL | Yes | Development |
| Staging | staging.hermes.dev | No | Development or Live |
| Production | api.hermes.dev | No | Live |

---

*Document version: 1.0*  
*Last updated: 2026-06-22*
