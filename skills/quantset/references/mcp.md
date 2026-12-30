# Connect QuantSet to Your AI Agent

Connect QuantSet to **Claude**, **Claude Code**, **Cursor**, **OpenAI Codex**, **ChatGPT**, **Hermes**, or **OpenClaw** in under 30 seconds, then run one live query to verify.

## 1. Claude (claude.ai & Claude Desktop — OAuth, No Key Copy-Paste)

1. Open **Settings → Connectors → Add custom connector**
2. Enter URL: `https://api.quantset.dev/mcp`
3. Complete sign-in in the browser (create a free account for **100 free credits** connected automatically, sign in to an existing account, or paste a `qsk_` API key)
4. Start a new chat, click **`+` → Connectors**, and enable **QuantSet**

*(Prefer local stdio in `claude_desktop_config.json`? See Cursor `npx` config below.)*

## 2. Claude Code

Remote Streamable HTTP with OAuth:
```bash
claude mcp add --transport http quantset https://api.quantset.dev/mcp
# Then run `/mcp` inside Claude Code to sign in, or pass a key directly:
claude mcp add --transport http quantset https://api.quantset.dev/mcp \
  --header "Authorization: Bearer mw_demo"
```

## 3. Cursor (`.cursor/mcp.json` or `~/.cursor/mcp.json`)

Direct remote HTTP (supports OAuth or Bearer header):
```json
{
  "mcpServers": {
    "quantset": {
      "url": "https://api.quantset.dev/mcp",
      "headers": {
        "Authorization": "Bearer mw_demo"
      }
    }
  }
}
```

Or via local `npx` launcher (`@quantset/mcp`, Node 20+):
```json
{
  "mcpServers": {
    "quantset": {
      "command": "npx",
      "args": ["-y", "@quantset/mcp"],
      "env": {
        "QUANTSET_API_KEY": "mw_demo"
      }
    }
  }
}
```

## 4. OpenAI Codex (`codex` CLI & Desktop)

```bash
codex mcp add quantset --url https://api.quantset.dev/mcp
codex mcp login quantset
```

## 5. Hermes Agent (Desktop, Headless VPS & Telegram/Discord Cron)

Local desktop (OAuth 2.1 — Hermes stores and refreshes the token automatically):
```bash
hermes mcp add quantset --url https://api.quantset.dev/mcp --auth oauth
hermes mcp login quantset
```
Headless VPS / Docker / Telegram or Discord Gateway (`~/.hermes/config.yaml`, no local browser needed):
```yaml
mcp_servers:
  quantset:
    url: "https://api.quantset.dev/mcp"
    headers:
      Authorization: "Bearer ${QUANTSET_API_KEY}"
```
Then run `/reload-mcp` or `hermes chat`. You can also install QuantSet's workflow skills directly via Hermes's well-known skill source:
```bash
hermes skills install well-known:https://quantset.dev/.well-known/skills/quantset
```
- **Recommended `hermes cron` daily morning briefing (8:30 AM ET to Telegram/Discord):** Have Hermes check overnight quotes, Form N-PORT ETF holdings overlap, new SEC Form 8-K Item 2.02 earnings timestamps, and open-market Form 4 insider buys (`transaction_code="P"`, `exclude_10b5_1=true`), plus `get_rate_card(view="account_status")` (0 credits) so it includes your 1-click Apple Pay top-up link before credits run out.
- **Note `us:`, `global:`, `crypto:`, `index:` canonical prefixes in `MEMORY.md`** so Hermes's `dcf-model`, `comps-analysis`, and `3-statement-model` skills prefer verified QuantSet SEC XBRL and Form N-PORT tools over unverified web scraping. If calling REST directly, have the user configure `QUANTSET_API_KEY` through Hermes's secret setup (never have the model edit `.env`).

## 6. OpenClaw

```bash
openclaw mcp add quantset \
  --url https://api.quantset.dev/mcp \
  --transport streamable-http \
  --auth oauth

openclaw mcp login quantset
openclaw mcp probe quantset
```

## 7. Verify With One Live Query

Ask your connected agent:
- *"Get the latest quotes for `us:NVDA`, `global:SHEL.L`, and `crypto:BTCUSDT`."*
- *"Run a 5-year DCF valuation on NVDA using live 10Y Treasury yields."*
- *"Check Apple's last 4 quarterly cash flow statements and share-count trend."*
