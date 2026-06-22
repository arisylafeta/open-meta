# Open Meta

Open Meta connects Facebook Messenger and Instagram DMs to a Hermes Agent setup.
It provides OAuth onboarding, webhook handling, message normalization, and a
`meta` CLI for setup and diagnostics.

## What it does

- Connect Facebook Pages for Messenger
- Connect Instagram Professional accounts for DMs
- Handle Meta OAuth, tokens, and webhook verification
- Normalize inbound Meta messages into Hermes conversation state
- Send replies back through the correct Meta Page token

## Requirements

Open Meta is a plugin-style project for Hermes Agent. Use it in an environment
where Hermes Agent is already available.

You will need:

- Python 3.10+
- A Meta App with Messenger + Instagram Messaging + Facebook Login for Business
- `META_APP_ID`, `META_APP_SECRET`, and `META_VERIFY_TOKEN`

## Quick start

1. Install the package in your Hermes Agent environment:

```bash
pip install -e .
```

2. Set Meta credentials:

```bash
export META_APP_ID="..."
export META_APP_SECRET="..."
export META_VERIFY_TOKEN="..."
```

3. Log in and discover assets:

```bash
meta auth login
meta assets list
```

4. Connect a Page and register webhooks:

```bash
meta pages connect <page_id>
meta webhooks register <page_id>
```

5. Start your Hermes gateway:

```bash
hermes gateway start
```

## CLI

- `meta auth login|status|logout|refresh`
- `meta assets list|inspect`
- `meta pages list|connect|disconnect`
- `meta instagram list|connect|disconnect`
- `meta webhooks verify|register|unregister|status|test`
- `meta messages listen|send|history|window`
- `meta doctor run`
- `meta tunnel start|status|stop`

## Documentation

- `docs/setup.md`
- `docs/local-testing.md`
- `docs/app-review.md`
- `docs/meta-research.md`
- `docs/meta-architecture.md`
- `docs/meta-cli-ux.md`
- `docs/meta-implementation-plan.md`

## Notes

- Development Mode works for app roles only.
- Real customer onboarding requires App Review + Business Verification.
- The design is multi-tenant and future-compatible with Telegram, Email, and web chat.
