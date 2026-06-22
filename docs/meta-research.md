# Hermes Meta CLI — Meta Platform Research Document

**Project:** Hermes Meta CLI  
**Purpose:** AI receptionist/operations agent for hotels via Facebook Messenger & Instagram Messaging  
**Date:** 2026-06-22  
**Status:** Research & Planning

---

## 1. Source Links

### Official Meta Documentation

| Topic | URL |
|-------|-----|
| Messenger Platform Overview | https://developers.facebook.com/docs/messenger-platform/overview/ |
| Messenger Platform Webhooks | https://developers.facebook.com/docs/messenger-platform/webhooks/ |
| Messenger Webhook Events Reference | https://developers.facebook.com/docs/messenger-platform/reference/webhook-events/ |
| Messenger Send Messages | https://developers.facebook.com/docs/messenger-platform/send-messages/ |
| Instagram Messaging Overview | https://developers.facebook.com/docs/instagram-messaging/overview/ |
| Instagram Messaging App Review | https://developers.facebook.com/docs/messenger-platform/instagram/app-review/ |
| Instagram Messaging App Review — Apps for Other Businesses | https://developers.facebook.com/docs/messenger-platform/instagram/app-review/apps-for-other-businesses/ |
| Instagram Send Message | https://developers.facebook.com/docs/messenger-platform/instagram/features/send-message/ |
| Instagram Platform Messaging API | https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/messaging-api/ |
| Facebook Login for Business | https://developers.facebook.com/docs/facebook-login/facebook-login-for-business/ |
| Permissions Reference | https://developers.facebook.com/docs/permissions/ |
| Long-Lived Access Tokens | https://developers.facebook.com/docs/facebook-login/guides/access-tokens/get-long-lived/ |
| Access Tokens Overview | https://developers.facebook.com/docs/facebook-login/guides/access-tokens |
| Graph API — Page Messages | https://developers.facebook.com/docs/graph-api/reference/page/messages/ |
| Graph API — Page Conversations | https://developers.facebook.com/docs/graph-api/reference/page/conversations/ |
| Meta Webhooks (Graph API) | https://developers.facebook.com/docs/graph-api/webhooks/ |
| Messenger App Review | https://developers.facebook.com/docs/messenger-platform/app-review/ |
| Business Login for Instagram | https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/business-login/ |
| Instagram API with Facebook Login for Business | https://developers.facebook.com/docs/instagram-platform/instagram-api-with-facebook-login/business-login-for-instagram/ |

---

## 2. Required Permissions Table

### For Messenger (Facebook Page Messaging)

| Permission | Purpose | Requires Review | Dev Access (Standard) |
|------------|---------|-----------------|----------------------|
| `pages_show_list` | List Pages the user manages | Yes (Advanced Access) | Yes, for app roles only |
| `pages_manage_metadata` | Subscribe to webhooks, update Page settings | Yes (Advanced Access) | Yes, for app roles only |
| `pages_messaging` | Send/receive Messenger messages | Yes (Advanced Access) | Yes, for app roles only |
| `pages_read_engagement` | Read Page engagement data | Yes (Advanced Access) | Yes, for app roles only |
| `business_management` | Dependency for above; manage business assets | Yes (Advanced Access) | Yes, for app roles only |

### For Instagram Messaging

| Permission | Purpose | Requires Review | Dev Access (Standard) |
|------------|---------|-----------------|----------------------|
| `instagram_basic` | Read Instagram account profile info & media | Yes (Advanced Access) | Yes, for app roles only |
| `instagram_manage_messages` | Read/respond to Instagram Direct messages | Yes (Advanced Access) | Yes, for app roles only |
| `pages_manage_metadata` | Subscribe Page webhooks (Page linked to IG) | Yes (Advanced Access) | Yes, for app roles only |
| `pages_show_list` | List Pages (to find linked IG account) | Yes (Advanced Access) | Yes, for app roles only |
| `business_management` | Dependency for Instagram messaging perms | Yes (Advanced Access) | Yes, for app roles only |

### Notes on Permissions

- **Dependencies:** `business_management` is a dependency for `pages_messaging`, `pages_show_list`, and `instagram_manage_messages`. This must be called out explicitly in App Review submissions.
- **Page Tasks:** The app user requesting tokens must be able to perform the `MESSAGING` and `MODERATE` tasks on the Page.
- **Standard Access:** In development mode, these permissions work for app admins, developers, and testers only.
- **Advanced Access:** Required to serve real customers (people without a role on the app). Requires App Review + Business Verification.

---

## 3. OAuth Flow Summary

### Step-by-Step Flow for Business Onboarding

```
1. Business owner clicks "Connect with Facebook" in Hermes dashboard
   → Redirects to Facebook Login for Business OAuth dialog

2. OAuth Dialog URL:
   https://www.facebook.com/v25.0/dialog/oauth
     ?client_id={APP_ID}
     &redirect_uri={REDIRECT_URI}
     &response_type=code
     &scope=pages_show_list,pages_manage_metadata,pages_messaging,
            pages_read_engagement,business_management,
            instagram_basic,instagram_manage_messages

3. Business owner authenticates and grants permissions
   → Meta redirects to REDIRECT_URI with ?code=AUTH_CODE

4. Hermes backend exchanges code for short-lived user token:
   POST https://graph.facebook.com/v25.0/oauth/access_token
     ?client_id={APP_ID}
     &client_secret={APP_SECRET}
     &code={AUTH_CODE}
     &redirect_uri={REDIRECT_URI}

5. Exchange short-lived token for long-lived user token:
   GET https://graph.facebook.com/v25.0/oauth/access_token
     ?grant_type=fb_exchange_token
     &client_id={APP_ID}
     &client_secret={APP_SECRET}
     &fb_exchange_token={SHORT_LIVED_TOKEN}
   → Returns long-lived token (valid ~60 days)

6. Get Pages and linked Instagram accounts:
   GET https://graph.facebook.com/v25.0/me/accounts
     ?fields=id,name,access_token,instagram_business_account
     &access_token={LONG_LIVED_TOKEN}
   → Returns Page ID, Page access token, and Instagram Business Account ID

7. Store Page access tokens securely in Hermes database
   → Page tokens do not expire unless:
      - User changes password
      - User revokes app permissions
      - Page admin removes the app
```

### Token Strategy

| Token Type | Lifetime | Refresh Strategy |
|------------|----------|------------------|
| Short-lived user token | ~1-2 hours | Exchange immediately for long-lived |
| Long-lived user token | ~60 days | Refresh before expiry; re-auth if expired |
| Page access token | No expiry (generally) | Monitor for revocation; re-onboard if invalid |
| Business Integration System User token | Never expires (default) | Use for server-to-server automated actions |

### Key OAuth Considerations

- **Facebook Login for Business** is the preferred method for business/tech provider apps.
- Use `config_id` (configuration ID) instead of raw `scope` when using Facebook Login for Business.
- Mobile SDKs get long-lived tokens by default.
- Web login tokens are short-lived by default and must be exchanged server-side.

---

## 4. Messenger Flow Summary

### How Messages Flow In (Receive)

```
Customer sends message to Facebook Page
    ↓
Meta delivers webhook POST to Hermes /webhook endpoint
    ↓
Hermes validates signature (X-Hub-Signature-256)
    ↓
Hermes parses payload:
  {
    "object": "page",
    "entry": [{
      "id": "<PAGE_ID>",
      "time": 1458692752478,
      "messaging": [{
        "sender": { "id": "<PSID>" },
        "recipient": { "id": "<PAGE_ID>" },
        "timestamp": 1458692752478,
        "message": {
          "mid": "mid.1457764197618:41d102a3e1ae206a38",
          "text": "hello, world!"
        }
      }]
    }]
  }
    ↓
Hermes AI agent processes message and generates reply
    ↓
Hermes sends reply via Send API
```

### How Messages Flow Out (Send)

```
Hermes sends POST to Graph API:
  POST https://graph.facebook.com/v25.0/{PAGE_ID}/messages
    ?access_token={PAGE_ACCESS_TOKEN}
  Body:
  {
    "recipient": { "id": "<PSID>" },
    "messaging_type": "RESPONSE",
    "message": { "text": "Hello! How can I help you today?" }
  }
```

### Messenger Send API Details

| Parameter | Required | Description |
|-----------|----------|-------------|
| `recipient.id` | Yes | Page-scoped ID (PSID) of the customer |
| `messaging_type` | Yes | `RESPONSE`, `UPDATE`, or `MESSAGE_TAG` |
| `message.text` | Yes (if text) | UTF-8 text of the message |
| `message.attachment` | Yes (if media) | Object with `type` and `payload` |
| `tag` | Yes (if MESSAGE_TAG) | Tag to bypass 24h window |

### Messaging Types

| Type | Use Case | Promotional? | Window |
|------|----------|--------------|--------|
| `RESPONSE` | Reply to received message | Yes | Within 24h |
| `UPDATE` | Proactive message | Yes | Within 24h |
| `MESSAGE_TAG` | Outside 24h window | **No** | Outside 24h (with valid tag) |

### Message Tags (for outside 24h window)

| Tag | Use Case | Availability |
|-----|----------|--------------|
| `HUMAN_AGENT` | Human agent response | Up to 7 days after last message |
| `ACCOUNT_UPDATE` | Account change notification | Non-recurring |
| `CONFIRMED_EVENT_UPDATE` | Event reminder/update | Upcoming/in-progress events |
| `POST_PURCHASE_UPDATE` | Purchase update | Recent purchase |
| `CUSTOMER_FEEDBACK` | Feedback request | Within 7 days |

**Note:** As of April 2026, some tags (`ACCOUNT_UPDATE`, `CONFIRMED_EVENT_UPDATE`, `POST_PURCHASE_UPDATE`) return error code 100. Only `HUMAN_AGENT` is confirmed reliable for Instagram Messaging.

### 24-Hour Messaging Window

- **Starts when:** Customer sends a message, clicks Get Started, clicks CTM ad, uses plugin, clicks m.me link, reacts to message, comments on post.
- **Inside window:** Can send promotional and non-promotional messages.
- **Outside window:** Must use `MESSAGE_TAG` with valid tag, or Sponsored Messages (paid).

### Page Access Tokens

- Obtained via `GET /me/accounts` with `pages_show_list` permission.
- Requested by a person who can perform `MESSAGING` and `MODERATE` tasks on the Page.
- Generally do not expire unless revoked.

### Local Testing Limitations (Dev Mode)

- App in **Development Mode** can only receive webhooks from people with a role on the app (admins, developers, testers).
- To test with real users, app needs **Advanced Access** (requires App Review).
- Use **Test Users** in App Dashboard for simulated testing.
- Use **ngrok** or similar tunnel for local webhook endpoint testing.

### Subscribing Page to Webhooks

```bash
# Subscribe Page to messages webhook
curl -i -X POST "https://graph.facebook.com/v25.0/<PAGE_ID>/subscribed_apps?subscribed_fields=messages&access_token=<PAGE_ACCESS_TOKEN>"

# Check current subscriptions
curl -i -X GET "https://graph.facebook.com/v25.0/<PAGE_ID>/subscribed_apps?access_token=<PAGE_ACCESS_TOKEN>"
```

**Requirements:**
- Page access token from someone with `MODERATE` task on the Page
- `pages_messaging` and `pages_manage_metadata` permissions

---

## 5. Instagram Flow Summary

### How Messages Flow In (Receive)

```
Customer sends DM to Instagram Professional account
    ↓
Message delivered to Instagram Inbox
    ↓
Webhook notification sent to Hermes /webhook endpoint
    ↓
Hermes validates signature and parses payload
    ↓
Payload structure is same as Messenger (object: "page")
    ↓
Sender ID is Instagram-scoped ID (IGSID)
    ↓
Hermes AI agent processes and generates reply
    ↓
Hermes sends reply via Send API (using linked Facebook Page)
```

### How Messages Flow Out (Send)

```
Hermes sends POST to Graph API:
  POST https://graph.facebook.com/v25.0/{PAGE_ID}/messages
    ?access_token={PAGE_ACCESS_TOKEN}
  Body:
  {
    "recipient": { "id": "<IGSID>" },
    "message": { "text": "Hello! How can I help you today?" }
  }
```

### Instagram-Specific Requirements

| Requirement | Details |
|-------------|---------|
| Account Type | Instagram Professional (Business or Creator) |
| Facebook Page | Must be linked to the Instagram Professional account |
| Page Task | `MESSAGE` task on the linked Facebook Page |
| Permissions | `instagram_basic`, `instagram_manage_messages`, `pages_manage_metadata` |
| App Ownership | App must be owned by a verified business (for Instagram Messaging) |

### Instagram Send API Constraints

| Constraint | Limit |
|------------|-------|
| Text message length | Max 1,000 characters |
| Images per message | Up to 10 images |
| Audio size | Max 25MB (aac, m4a, wav, mp4) |
| Image size | Max 8MB (png, jpeg) |
| Video size | Max 25MB (mp4, ogg, avi, mov, webm) |
| File size | Max 25MB (pdf) |

### Supported Instagram Message Types

- Text (including links)
- Images (up to 10 per message)
- Video
- Audio
- File (PDF)
- Media share (Instagram post via `MEDIA_SHARE` type)
- Heart sticker (`like_heart`)
- Reactions (`react` / `unreact`)
- Reply to specific message (`reply_to` with `mid`)

### Instagram Inbox Behavior

- **Primary/General/Requests folders:** Not supported via API (no folder info in webhooks).
- **Read status:** API messages are not marked as Read in Instagram app until a reply is sent.
- **Third-party replies:** Conversations moved to General folder when replied via API.
- **Group messaging:** Not supported.
- **Creator accounts:** Must send an API request using Instagram Conversations API before receiving webhooks.

### Instagram Webhook Fields

| Field | Description |
|-------|-------------|
| `messages` | Received messages (includes echoes for Instagram since no separate `message_echoes`) |
| `messaging_optins` | Opt-in events |
| `messaging_postbacks` | Postback/button clicks (Icebreaker, Generic Template buttons) |
| `messaging_referrals` | Conversation resumed via ig.me link or ad |
| `messaging_seen` | Message read by customer (Instagram-specific; Messenger uses `message_reads`) |

### Instagram Messaging Policy

- **24-hour window** applies same as Messenger.
- **Human Agent escalation required:** Apps must provide a path to human agent.
- **Automated experience disclosure:** Required by law in some jurisdictions (California, Germany). Recommended best practice everywhere.
- **Only `HUMAN_AGENT` tag** is available for Instagram Messaging outside the 24h window.

---

## 6. Webhook Requirements

### Endpoint Requirements

| Requirement | Details |
|-------------|---------|
| Protocol | HTTPS only |
| Certificate | Valid TLS/SSL certificate required |
| Self-signed | **Not supported** |
| Response time | Must return `200 OK` within **5 seconds** |
| Response code | `200 OK` for successful receipt; `404` for non-page events |

### Verification Challenge (GET)

When configuring webhooks in App Dashboard, Meta sends a verification request:

```
GET /webhook?hub.mode=subscribe&hub.verify_token=MY_TOKEN&hub.challenge=1158201444
```

**Your endpoint must:**
1. Verify `hub.verify_token` matches the token configured in App Dashboard
2. Respond with the `hub.challenge` value
3. Return `200 OK`

```javascript
// Example verification handler
app.get("/webhook", (req, res) => {
  const mode = req.query["hub.mode"];
  const token = req.query["hub.verify_token"];
  const challenge = req.query["hub.challenge"];

  if (mode === "subscribe" && token === config.verifyToken) {
    res.status(200).send(challenge);
  } else {
    res.sendStatus(403);
  }
});
```

### Signature Validation (POST)

Meta signs all webhook payloads with HMAC SHA256:

```
Header: X-Hub-Signature-256: sha256=<SIGNATURE>
```

**Validation steps:**
1. Extract signature from header (after `sha256=`)
2. Generate HMAC SHA256 of the raw request body using your App Secret
3. Compare signatures (constant-time comparison)
4. **Important:** Meta uses escaped unicode version of payload with lowercase hex digits

```javascript
const crypto = require("crypto");

function verifySignature(req, res, buf) {
  const signature = req.headers["x-hub-signature-256"];
  if (!signature) {
    console.warn("Missing signature");
    return;
  }

  const elements = signature.split("=");
  const signatureHash = elements[1];
  const expectedHash = crypto
    .createHmac("sha256", config.appSecret)
    .update(buf)
    .digest("hex");

  if (signatureHash !== expectedHash) {
    throw new Error("Invalid signature");
  }
}
```

### Retry Behavior

| Scenario | Behavior |
|----------|----------|
| Failed delivery | Immediate retries several times |
| 15 minutes of failures | Alert sent to developer account |
| 1 hour of failures | **Webhooks Disabled** alert; app unsubscribed |
| Recovery | Must re-subscribe to webhooks after fixing issues |

### Idempotency Considerations

- Webhooks may be delivered multiple times (retries).
- Use `message.mid` (message ID) to deduplicate.
- Process messages idempotently — same `mid` = same message.
- Multiple messages during outage may not arrive in order; use `timestamp` field for ordering.

### Messenger Webhook Payload Shape

```json
{
  "object": "page",
  "entry": [
    {
      "id": "<PAGE_ID>",
      "time": 1458692752478,
      "messaging": [
        {
          "sender": { "id": "<PSID>" },
          "recipient": { "id": "<PAGE_ID>" },
          "timestamp": 1458692752478,
          "message": {
            "mid": "mid.1457764197618:41d102a3e1ae206a38",
            "text": "hello, world!",
            "quick_reply": { "payload": "<PAYLOAD>" },
            "attachments": [
              {
                "type": "image",
                "payload": { "url": "<IMAGE_URL>" }
              }
            ]
          }
        }
      ]
    }
  ]
}
```

### Instagram Webhook Payload Shape

Instagram uses the same payload structure as Messenger (`object: "page"`). Key differences:
- Sender ID is Instagram-scoped ID (IGSID)
- `message_echoes` not available as separate field; echoes included in `messages` subscription
- `messaging_seen` used instead of `message_reads`

### Testing with ngrok

```bash
# Start ngrok tunnel to local webhook server
ngrok http 1337

# Configure webhook URL in App Dashboard:
# https://<NGROK_ID>.ngrok.io/webhook

# Test verification
curl -X GET "https://<NGROK_ID>.ngrok.io/webhook?hub.verify_token=YOUR_TOKEN&hub.challenge=CHALLENGE_ACCEPTED&hub.mode=subscribe"

# Test event delivery
curl -H "Content-Type: application/json" -X POST "https://<NGROK_ID>.ngrok.io/webhook" \
  -d '{"object": "page", "entry": [{"messaging": [{"message": "TEST_MESSAGE"}]}]}'
```

### Production Verification

- Ensure HTTPS endpoint is publicly accessible
- Verify token is kept secret (not in client-side code)
- App Secret used for signature validation must never be exposed
- Implement proper error handling and logging
- Monitor webhook delivery status in App Dashboard

---

## 7. App Review Blockers

### What Requires App Review (Advanced Access)

| Permission / Feature | Standard Access | Advanced Access |
|---------------------|-----------------|-----------------|
| `pages_show_list` | App roles only | All users |
| `pages_manage_metadata` | App roles only | All users |
| `pages_messaging` | App roles only | All users |
| `pages_read_engagement` | App roles only | All users |
| `instagram_basic` | App roles only | All users |
| `instagram_manage_messages` | App roles only | All users |
| `business_management` | App roles only | All users |
| Webhooks from real customers | No | Yes |

### What Can Be Tested Before Review (Dev Mode)

- All API endpoints with app admins/developers/testers
- Webhook events from people with app roles
- Message sending/receiving for test Pages and Instagram accounts
- OAuth flow with test users
- Full functionality using Graph API Explorer

### What Blocks Real Client Onboarding

1. **App Review not approved** → Cannot get Advanced Access for messaging permissions
2. **Business Verification not complete** → Required for Advanced Access
3. **App in Development Mode** → Only app roles can interact
4. **Missing permissions** → API calls return permission errors
5. **Page not subscribed to webhooks** → No real-time message notifications
6. **Instagram Professional account not linked to Page** → Cannot use Instagram Messaging

### App Review Submission Requirements

#### For Messenger

- Screencast showing:
  1. Complete Facebook Login flow granting permissions
  2. App sending a message to a Messenger user
  3. Message received and displayed in Messenger client
  4. cURL request or API integration helper usage

#### For Instagram Messaging (Apps for Other Businesses)

- Screencast showing:
  1. How to log into your app
  2. How to grant permissions via Facebook Login for Business
  3. How to set up automated experience or custom inbox
  4. How to initiate a conversation and test message processing
  5. How to handle unsent messages
  6. How to set up quick replies, ice breakers, or generic templates (if applicable)

- Step-by-step instructions for reviewers
- Platform settings set to **Website** with testing URL
- Test credentials (if not using Facebook Login for Business for app access)

#### Business Management Permission

- Must explicitly state this is a dependency for `pages_messaging`, `pages_show_list`, and `instagram_manage_messages`
- Screencast must show Page admin navigating login flow and selecting Pages/Instagram handles

### Human Agent Feature (Optional)

- Only request if you have custom inbox with human agent escalation
- Explain why agents need up to 7 days to respond
- Show human agent responding to a message in screencast

---

## 8. Risks

### Technical Risks

| Risk | Impact | Mitigation |
|------|--------|------------|
| **App Review rejection** | High — blocks all customer onboarding | Prepare thorough screencast; follow guidelines exactly; submit for "Apps for Other Businesses" |
| **Business Verification failure** | High — required for Advanced Access | Ensure business has valid documentation; legal business name matches |
| **Webhook delivery failures** | Medium — missed messages | Implement robust retry handling; monitor webhook health; use timestamp ordering |
| **Token revocation** | Medium — loss of access | Implement token health checks; notify user to re-authenticate; graceful degradation |
| **Rate limiting** | Medium — API errors | Implement exponential backoff; cache where possible; monitor rate limit headers |
| **24-hour window expiration** | Low-Medium — cannot reply | Use `HUMAN_AGENT` tag for hotel operations; ensure AI responds promptly |
| **Instagram Creator account webhooks** | Low — requires manual API call | Document requirement; implement Conversations API call during onboarding |
| **Message ordering issues** | Low — during outages | Always use `timestamp` field for chronological ordering; implement deduplication |

### Business Risks

| Risk | Impact | Mitigation |
|------|--------|------------|
| **Meta policy changes** | High — could disable features | Stay updated on changelog; build flexible architecture; have fallback channels |
| **Platform dependency** | High — single point of failure | Plan for multi-channel support (WhatsApp, SMS, email) |
| **App Review delays** | Medium — slows go-to-market | Submit early; have demo-ready MVP; use Standard Access for internal testing |
| **Customer data privacy** | High — regulatory compliance | Implement proper data handling; complete Data Use Checkup; follow GDPR/CCPA |
| **Human agent requirement** | Medium — operational cost | Build clear escalation path; use `HUMAN_AGENT` tag; document handoff process |
| **Automated experience disclosure** | Low — legal requirement | Add bot disclosure at conversation start; especially for CA/DE users |

---

## 9. Recommended MVP Path

### Phase 1: Internal Demo (Before App Review)

**Goal:** Build a working demo that can be shown to stakeholders and used for App Review submission.

1. **Create Meta App**
   - Business type app
   - Add Messenger and Instagram Messaging products
   - Add Facebook Login for Business product

2. **Set Up Test Environment**
   - Create test Facebook Page
   - Create test Instagram Professional account (Business)
   - Link Instagram account to Facebook Page
   - Add test users to app (developers, testers)

3. **Implement OAuth Flow**
   - Build "Connect with Facebook" button in Hermes dashboard
   - Implement token exchange (short-lived → long-lived → Page token)
   - Store tokens securely
   - Display connected Pages and Instagram accounts

4. **Implement Webhook Endpoint**
   - HTTPS endpoint with verification challenge handler
   - Signature validation with App Secret
   - Parse and log incoming messages
   - Return 200 OK within 5 seconds

5. **Implement Message Reception**
   - Subscribe test Page to `messages` webhook
   - Parse Messenger and Instagram message payloads
   - Extract PSID/IGSID, message text, attachments
   - Store messages in database

6. **Implement Message Sending**
   - Send text replies via `/{PAGE_ID}/messages`
   - Use `messaging_type: "RESPONSE"`
   - Handle basic errors (rate limits, invalid tokens)

7. **Build Simple AI Response**
   - Rule-based or simple LLM integration
   - Respond to common hotel queries (booking, amenities, check-in)
   - Include bot disclosure at conversation start

8. **Test End-to-End**
   - Send message to test Page from personal account
   - Verify webhook delivery
   - Verify AI response is sent and received
   - Repeat for Instagram DMs

### Phase 2: App Review Preparation

1. **Record Screencast**
   - Show business owner logging into Hermes
   - Show Facebook Login permission grant
   - Show connected Page/Instagram account
   - Show customer sending message
   - Show AI response within 30 seconds
   - Show message received in Messenger/Instagram client

2. **Prepare Step-by-Step Instructions**
   - Clear instructions for App Review team
   - Include test account credentials (if needed)
   - Document any trigger phrases or special setup

3. **Submit for App Review**
   - Request Advanced Access for all required permissions
   - Submit screencast and instructions
   - Wait for review (typically days to weeks)

### Phase 3: Production Launch

1. **Business Verification**
   - Complete Business Verification in App Dashboard
   - Ensure legal business name and documentation are correct

2. **Onboard First Hotel**
   - Guide hotel through Facebook Login flow
   - Verify Page and Instagram account connection
   - Subscribe Page to webhooks
   - Test with real customer messages

3. **Monitor and Iterate**
   - Track webhook delivery health
   - Monitor API rate limits
   - Collect feedback on AI responses
   - Implement human agent escalation path

### MVP Timeline Estimate

| Phase | Duration |
|-------|----------|
| Phase 1: Internal Demo | 2-3 weeks |
| Phase 2: App Review Prep & Submission | 1-2 weeks |
| App Review Wait Time | 1-4 weeks |
| Phase 3: Production Launch | 1-2 weeks |
| **Total** | **5-11 weeks** |

### Key Decisions for MVP

1. **Start with Messenger only** or **Messenger + Instagram simultaneously?**
   - Recommendation: Build both simultaneously since APIs are nearly identical
   - Instagram requires linked Facebook Page anyway

2. **Use Facebook Login for Business or manual OAuth?**
   - Recommendation: Facebook Login for Business (preferred for business apps)
   - Use configuration ID approach

3. **Token storage strategy**
   - Store Page access tokens encrypted at rest
   - Implement token refresh monitoring
   - Plan for re-authentication flow

4. **Webhook handling architecture**
   - Queue webhook events for async processing
   - Respond 200 OK immediately, then process
   - Implement idempotency with message ID deduplication

---

## Appendix A: Common Error Codes

| Error Code | Description | Resolution |
|------------|-------------|------------|
| 100 | Invalid parameter | Check API request parameters |
| 190 | Invalid OAuth 2.0 Access Token | Refresh or re-authenticate |
| 200 | Permissions error | Check granted permissions; request Advanced Access |
| 368 | Action deemed abusive | Review messaging policy; reduce frequency |
| 613 | Rate limit exceeded | Implement backoff; reduce API call frequency |
| 551 | Person not available | User may have blocked Page or deleted account |
| 10900 | Activity already replied to | Deduplicate messages |
| 10903 | User can't reply to this activity | Check conversation status |
| 10904 | Page has messages disabled | Page settings issue |
| 1545041 | Messaging window closed | Use MESSAGE_TAG or wait for user initiation |
| 80006 | Too many Messenger API calls | Wait and retry; implement rate limiting |

---

## Appendix B: Useful Tools

| Tool | URL | Purpose |
|------|-----|---------|
| Graph API Explorer | https://developers.facebook.com/tools/explorer | Test API calls interactively |
| Webhooks Test Tool | App Dashboard > Messenger/Instagram > Settings | Send test webhook events |
| Access Token Debugger | https://developers.facebook.com/tools/debug/accesstoken | Inspect token metadata |
| App Dashboard | https://developers.facebook.com/apps | Manage app settings, products, review |
| Meta Status | https://metastatus.com/ | Check platform outages |
| ngrok | https://ngrok.com | Local webhook tunneling |

---

*Document compiled from official Meta for Developers documentation as of June 2026. Always refer to the latest official documentation for the most current information.*
