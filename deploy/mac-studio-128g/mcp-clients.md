# MCP client snippets for the Mac Studio intranet gateway

Replace `mac-studio.legal.internal` with the intranet hostname or IP. Each colleague uses their own bearer token. Document bytes stay on the intranet.

## Cursor

```json
{
  "mcpServers": {
    "legal-intranet": {
      "url": "http://mac-studio.legal.internal:8765/mcp",
      "headers": {
        "Authorization": "Bearer <your-user-token>"
      }
    }
  }
}
```

## Claude Desktop

```json
{
  "mcpServers": {
    "legal-intranet": {
      "command": "python",
      "args": ["-m", "src.cli", "--server", "http://mac-studio.legal.internal:8765", "--token", "<your-user-token>", "mcp", "--transport", "stdio"]
    }
  }
}
```

For remote HTTP:

```json
{
  "mcpServers": {
    "legal-intranet": {
      "url": "http://mac-studio.legal.internal:8765/mcp",
      "headers": { "Authorization": "Bearer <your-user-token>" }
    }
  }
}
```

## Codex / generic MCP client

```json
{
  "transport": "streamable-http",
  "url": "http://mac-studio.legal.internal:8765/mcp",
  "headers": {
    "Authorization": "Bearer <your-user-token>"
  }
}
```

SSE endpoint for older clients: `http://mac-studio.legal.internal:8765/sse`.

## Thin CLI from a colleague laptop

```bash
redactor-cli --server http://mac-studio.legal.internal:8765 --token "$LEGAL_TOKEN" detect contract.txt --engine hybrid
redactor-cli --server http://mac-studio.legal.internal:8765 --token "$LEGAL_TOKEN" redact contract.txt --output contract.redacted.txt --mapping contract.mapping.json --password '...'
```
