# cc-proxy

An auth-injecting reverse proxy for Claude Code.

A client machine that has **no** Claude license runs Claude Code pointed at this
server. The server holds the real Anthropic API key, validates a shared proxy
token, swaps in the real key, and transparently forwards every request to
`api.anthropic.com` — streaming responses straight back to the client.

```
Claude Code (client, no license)
   │  ANTHROPIC_BASE_URL=http://server:8787
   │  ANTHROPIC_API_KEY=<PROXY_TOKEN>
   ▼
cc-proxy (server, holds real key)  ──►  api.anthropic.com
```

## Server setup (Docker)

1. Create your config:

   ```bash
   cp .env.example .env
   # edit .env: set ANTHROPIC_API_KEY to your real sk-ant-... key,
   # and PROXY_TOKEN to a long random string:
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

2. Build and run:

   ```bash
   docker compose up -d --build
   ```

3. Verify it's healthy:

   ```bash
   curl http://localhost:8787/healthz      # -> {"ok":true}
   ```

The proxy listens on port `8787` (change `PORT` in `.env`).

## Client setup (the machine running Claude Code)

Set two environment variables, then run `claude` normally:

```bash
export ANTHROPIC_BASE_URL="http://<server-host>:8787"
export ANTHROPIC_API_KEY="<the PROXY_TOKEN from the server's .env>"

claude
```

Make it permanent by adding those two `export` lines to `~/.bashrc` /
`~/.zshrc`, or per-project in Claude Code's `.claude/settings.json`:

```json
{
  "env": {
    "ANTHROPIC_BASE_URL": "http://<server-host>:8787",
    "ANTHROPIC_API_KEY": "<PROXY_TOKEN>"
  }
}
```

> The client's `ANTHROPIC_API_KEY` is the **proxy token**, never the real key.
> The real key never leaves the server.

## Notes

- **Trusted networks only.** This setup assumes the proxy is reachable only over
  a LAN/VPN/SSH tunnel. It speaks plain HTTP. If you ever expose it publicly,
  put it behind TLS (a reverse proxy like Caddy/nginx) and keep `PROXY_TOKEN`
  set — without TLS the token and traffic travel in the clear.
- **Transparent forwarding.** Any Anthropic endpoint Claude Code uses
  (`/v1/messages`, token counting, etc.) works without changes, including SSE
  streaming.
- **Billing & terms.** All usage bills to the server's API key. Make sure
  sharing the key this way is consistent with your Anthropic agreement.

## Running without Docker

```bash
pip install -r requirements.txt
ANTHROPIC_API_KEY=sk-ant-... PROXY_TOKEN=... python server.py
```
