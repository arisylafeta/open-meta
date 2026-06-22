# Open Meta CLI Reference

## Auth
- `meta auth login`
- `meta auth status`
- `meta auth logout`
- `meta auth refresh`

## Assets
- `meta assets list`
- `meta assets inspect <asset_id>`

## Pages
- `meta pages list`
- `meta pages connect <page_id>`
- `meta pages disconnect <page_id>`

## Instagram
- `meta instagram list`
- `meta instagram connect <ig_account_id>`
- `meta instagram disconnect <ig_account_id>`

## Webhooks
- `meta webhooks verify`
- `meta webhooks register <page_id>`
- `meta webhooks unregister <page_id>`
- `meta webhooks status <page_id>`
- `meta webhooks test <page_id>`

## Messages
- `meta messages listen`
- `meta messages send --to <id> --text "..."`
- `meta messages history --with <id>`
- `meta messages window --with <id>`

## Diagnostics
- `meta doctor run`

## Tunnel
- `meta tunnel start`
- `meta tunnel status`
- `meta tunnel stop`
