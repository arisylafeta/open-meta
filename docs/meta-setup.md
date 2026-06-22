# Meta (Messenger + Instagram) Setup Guide

This guide walks you through connecting Hermes to Facebook Messenger and Instagram DMs via the Meta Graph API.

## Prerequisites

Before you start, make sure you have:

- A Meta developer account at [developers.facebook.com](https://developers.facebook.com).
- A Facebook Page that you administer (for Messenger).
- An Instagram Business account linked to that Facebook Page (for Instagram DMs).
- The `hermes-meta` plugin installed and available in your Hermes environment.

## Step 1: Create a Meta App

1. Go to the Meta App Dashboard and click **Create App**.
2. Choose **Other** as the app type, then select **Business**.
3. Give your app a name, for example `hermes-meta-app`.
4. Note the **App ID** and **App Secret** from the app dashboard. You will need both later.

## Step 2: Add Products

In the left sidebar of your app dashboard, click **Add Product** and add:

- **Messenger** — click **Set Up**.
- **Instagram** — click **Set Up** (this requires the linked Instagram Business account).

You do not need to configure everything in the dashboard; the `hermes-meta` CLI will handle most of it.

## Step 3: Add Facebook Login for Business

1. In the **Add Product** section, add **Facebook Login for Business**.
2. Under **Settings > Facebook Login for Business**, add your OAuth redirect URI.
   - For local CLI login the default is:
     ```
     https://localhost:8080/meta/auth/callback
     ```
   - Adjust the host and port to match your `hermes-meta auth login` listener.

## Step 4: Set Webhook Credentials

1. In your app dashboard, open **Messenger > Settings**.
2. Scroll to **Webhooks** and choose the Page you want to subscribe.
3. Set the **Callback URL** to the public URL where the Hermes gateway is reachable, for example:
   ```
   https://your-host.example.com/meta/webhook
   ```
4. Choose a strong **Verify Token** and save it. Both the gateway and the dashboard must use the same value.
5. Subscribe to at least `messages` and `messaging_postbacks` webhook fields.

Repeat the webhook configuration in **Instagram > Settings** if you want Instagram DMs.

## Step 5: Authenticate with Meta

Run the login flow from your terminal:

```bash
hermes-meta auth login
```

This opens a browser for Facebook Login. After authorizing, a long-lived user token is stored in `~/.hermes/auth.json`.

## Step 6: List Available Assets

Check what Pages and Instagram accounts Meta sees for your token:

```bash
hermes-meta assets list
```

You should see the Facebook Page ID and, if linked, the Instagram Business Account ID.

## Step 7: Connect a Facebook Page

Connect the Page to Hermes so outbound messages can use its Page Access Token:

```bash
hermes-meta pages connect <PAGE_ID>
```

Replace `<PAGE_ID>` with the numeric Facebook Page ID from the previous step.

## Step 8: Connect an Instagram Business Account

If your Page has a linked Instagram Business account, connect it too:

```bash
hermes-meta instagram connect <IG_BUSINESS_ACCOUNT_ID>
```

Replace `<IG_BUSINESS_ACCOUNT_ID>` with the numeric Instagram Business Account ID shown by `assets list`.

## Step 9: Register Webhooks for the Page

Tell Meta to deliver webhooks for the connected Page:

```bash
hermes-meta webhooks register <PAGE_ID>
```

You should see a success message. If it fails, double-check the callback URL, verify token, and app secret.

## Step 10: Validate the Installation

Run the built-in diagnostics:

```bash
hermes-meta doctor
```

This checks:

- App secret and verify token are configured.
- Page tokens are present and valid.
- Webhooks are registered.
- Instagram account linkage, if applicable.

Fix any reported issues before starting the gateway.

## Step 11: Start the Gateway

Start Hermes with the Meta platform enabled:

```bash
hermes gateway start
```

If the webhook callback URL is publicly reachable, Meta will immediately start delivering Messenger and Instagram events to Hermes.

## Required Environment Variables

You can also configure the plugin through environment variables. The most important ones are:

| Variable | Description |
|----------|-------------|
| `META_APP_ID` | Your Meta App ID. |
| `META_APP_SECRET` | Your Meta App Secret (used for HMAC verification). |
| `META_VERIFY_TOKEN` | Webhook verify token shared with Meta. |
| `META_PAGE_ID` | Default Facebook Page ID. |
| `META_PAGE_ACCESS_TOKEN` | Page Access Token (usually obtained via `pages connect`). |
| `META_IG_BUSINESS_ACCOUNT_ID` | Optional linked Instagram Business Account ID. |
| `META_TENANT_ID` | Optional tenant ID (default: `default`). |
| `META_WEBHOOK_HOST` / `META_WEBHOOK_PORT` / `META_WEBHOOK_PATH` | Optional webhook bind settings. |
| `META_API_VERSION` | Optional Graph API version (default: `v25.0`). |

For a production deployment, prefer storing tokens via the CLI (`pages connect`, `instagram connect`) instead of environment variables.
