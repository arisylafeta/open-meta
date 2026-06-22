# Meta (Messenger + Instagram) Local Testing Guide

When you develop locally, Meta cannot reach `localhost` directly for webhooks. This guide shows how to use an HTTPS tunnel, test users, and the `hermes-meta doctor` command to iterate safely without a production deployment.

## 1. Expose Local Gateway with ngrok

1. Install [ngrok](https://ngrok.com/) if you have not already.
2. Start a tunnel to the Hermes webhook port (default `8091`):
   ```bash
   ngrok http 8091
   ```
3. Copy the HTTPS URL ngrok gives you, for example:
   ```
   https://a1b2c3d4.ngrok.io
   ```

> Keep ngrok running while you test. The URL changes every time ngrok restarts, so you must update the Meta dashboard accordingly.

## 2. Configure the Webhook URL in Meta

1. Open your app in the Meta App Dashboard.
2. Go to **Messenger > Settings > Webhooks**.
3. Click **Edit Callback URL**.
4. Paste your ngrok URL plus the webhook path:
   ```
   https://a1b2c3d4.ngrok.io/meta/webhook
   ```
5. Enter the same verify token you configured in Hermes.
6. Subscribe to `messages` and `messaging_postbacks`.

If you are testing Instagram too, repeat the callback URL under **Instagram > Settings > Webhooks**.

## 3. Verify Webhook Handshake

After saving the callback URL, Meta immediately sends a verification GET request. The Hermes gateway should respond with the challenge.

If Meta reports a verification failure:

- Confirm the gateway is running: `hermes gateway start`.
- Confirm the callback URL is reachable from the public internet.
- Confirm the verify token matches exactly in both Hermes and the dashboard.
- Check gateway logs for `meta: webhook verification failed`.

You can also trigger a manual test with curl:

```bash
curl -G "https://a1b2c3d4.ngrok.io/meta/webhook" \
  -d "hub.mode=subscribe" \
  -d "hub.verify_token=YOUR_VERIFY_TOKEN" \
  -d "hub.challenge=12345"
```

Expected response: `12345`.

## 4. Use Meta Test Users

Apps in **Development Mode** cannot message real Facebook or Instagram accounts unless those accounts are added as testers.

1. In the app dashboard, go to **Roles > Test Users**.
2. Create one or more test users.
3. Use the test user's credentials to log in to Facebook / Instagram.
4. Message your Facebook Page or Instagram Business account.

Messages from test users will appear on the webhook path and be handled by Hermes.

## 5. Send Test Messages

### Messenger

1. Log in as a test user.
2. Open your Facebook Page.
3. Click **Send Message** and type something.
4. Watch the gateway logs. You should see an inbound event and, if the agent is configured, a reply.

### Instagram

1. Log in to the Instagram mobile app or web as a test user.
2. Find the linked Instagram Business account.
3. Send a DM.
4. The event will arrive on the same webhook path; Hermes parses the channel from the Instagram-scoped sender ID.

## 6. Run Diagnostics

The CLI can self-check most of the local setup:

```bash
hermes-meta doctor
```

Look for these common items:

- ✅ App secret configured.
- ✅ Verify token configured.
- ✅ Page token valid.
- ✅ Webhook subscribed.
- ✅ Instagram account linked (if used).

If a check fails, the command prints a hint.

## 7. Common Issues and Solutions

### `X-Hub-Signature-256` verification fails

- `META_APP_SECRET` must match the app dashboard exactly.
- The signature is computed over the raw request body; do not let proxies re-encode JSON.

### Webhooks are not delivered

- ngrok URL may have changed; update the dashboard.
- The app is still in Development Mode; only test users and app admins can trigger events.
- The subscribed webhook fields do not include `messages` or `messaging_postbacks`.

### Outbound messages are rejected with code 190

- The Page Access Token is expired or missing.
- Run `hermes-meta pages connect <PAGE_ID>` again.

### Outbound messages are rejected with message "Messaging window closed" (code 1545041)

 outside the 24-hour customer-service window.
   - Wait for the test user to send another message, or use a supported message tag such as `HUMAN_AGENT` if your app has permission.

### Instagram messages arrive as Messenger

- Confirm the Page has a linked Instagram Business Account.
- Confirm `hermes-meta instagram connect <IG_BUSINESS_ACCOUNT_ID>` succeeded.
- The current heuristic treats Instagram-only pages as Instagram. If both Messenger and Instagram are enabled, the parser defaults to Messenger unless the sender context is clearly Instagram.

## 8. Stopping Local Tests

When you are done:

1. Stop `hermes gateway start` with Ctrl-C.
2. Stop ngrok.
3. Remove or update the webhook callback URL in the Meta dashboard so it does not point to a stale tunnel.
