# MCP Server: Incidents Manager & Inventory

**Status**: MVP implementation with OAuth authentication structure and read-only inventory enforcement.

## Overview

This MCP (Model Context Protocol) server exposes tools for:

1. **Incidents Manager**: Create, retrieve, update status, and list support tickets
2. **Inventory (Read-Only)**: Query product stock levels by product ID or list all products by country

The server is protected by OAuth 2.0 bearer token authentication and applies the principle of least privilege with scope-based access control.

## Transport Modes

### Stdio (Local Embedding)
For embedding in a single agent/client:
```bash
python -m mcps.incidents_inventory_server.server
```

The server speaks MCP protocol over stdin/stdout and communicates with the backend APIs over HTTP.

### HTTP (Future: Multiple Remote Clients)
For serving multiple remote MCP clients:
```bash
python -m mcps.incidents_inventory_server.server --transport http --host 0.0.0.0 --port 3000
```

Requires wrapping with FastAPI/Starlette to expose HTTP endpoints.

## Authentication & Authorization

### OAuth 2.0 Bearer Token

All tool invocations require an OAuth 2.0 bearer token:
```
Authorization: Bearer eyJhbGc...
```

**Token validation** (scope-based, MVP):
- Tokens are currently logged; full JWT validation against JWKS is in `auth.py`
- Future: Validate JWT signature, `iss` (issuer), `aud` (audience), `exp` (expiration)
- Scopes:
  - `incidents:read` → `get_incident`, `list_incidents`
  - `incidents:write` → `create_incident`, `update_incident_status`
  - `inventory:read` → `get_inventory_product`, `list_inventory_products`

### Environment Variables

```bash
# Service URLs
MCP_INCIDENT_SERVICE_URL=http://localhost:8000
MCP_INVENTORY_SERVICE_URL=http://localhost:8000

# OAuth / OIDC
MCP_OAUTH_PROVIDER_URL=https://oauth.example.com
MCP_OAUTH_AUDIENCE=incidents-inventory-mcp
MCP_OAUTH_CLIENT_ID=your-client-id  # Optional

# Logging
MCP_LOG_LEVEL=INFO
```

## Tools

### Incidents Manager Tools

#### `create_incident`
Create a new support ticket.

**Input Schema**:
```json
{
  "category": "technical_issue | feature_request | bug_report | user_inquiry | escalation",
  "origin": "phone | email | in_person | branch",
  "branch": "string (branch code)",
  "title": "string (optional)",
  "description": "string (optional)"
}
```

**Returns**: Created incident object with `id`, `status`, `created_at`, etc.

**Exit Codes**:
- `201`: Success
- `400`: Validation error (missing required fields, invalid category/origin/branch)
- `401`: Unauthorized (missing/invalid token)
- `500`: Server error

---

#### `get_incident`
Retrieve a specific incident by ID.

**Input Schema**:
```json
{
  "incident_id": "integer"
}
```

**Returns**: Incident object with full details.

**Exit Codes**:
- `200`: Success
- `400`: Invalid incident_id
- `401`: Unauthorized
- `404`: Incident not found
- `500`: Server error

---

#### `update_incident_status`
Update incident status via the lifecycle endpoint (`PATCH /api/incidents/{id}/status`).

Valid status transitions:
- `open` → `in_progress`, `discarded`
- `in_progress` → `resolved`, `discarded`
- `resolved`, `discarded` → (terminal, no transitions)

**Input Schema**:
```json
{
  "incident_id": "integer",
  "status": "open | in_progress | resolved | discarded"
}
```

**Returns**: Updated incident object.

**Exit Codes**:
- `200`: Success
- `400`: Invalid status transition or invalid incident_id
- `401`: Unauthorized
- `404`: Incident not found
- `500`: Server error

---

#### `list_incidents`
List incidents with optional filters.

**Input Schema**:
```json
{
  "status": "open | in_progress | resolved | discarded (optional)",
  "category": "technical_issue | ... (optional)",
  "origin": "phone | email | ... (optional)",
  "branch": "string (optional)"
}
```

**Returns**:
```json
{
  "incidents": [ {...}, {...} ],
  "count": 42,
  "filters_applied": { ... }
}
```

**Exit Codes**:
- `200`: Success (may be empty list)
- `401`: Unauthorized
- `500`: Server error

---

### Inventory Tools (READ-ONLY)

By design, inventory tools **cannot** modify data. The server:
1. Only implements GET operations
2. Marks responses with `"_access_level": "READ_ONLY"`
3. Returns explicit error if any client attempts a write operation

#### `get_inventory_product`
Retrieve inventory data for a single product.

**Input Schema**:
```json
{
  "product_id": "integer"
}
```

**Returns**:
```json
{
  "id": 123,
  "name": "Coffee Beans",
  "category": "raw_materials",
  "current_stock": 5000.5,
  "unit": "kg",
  "country": "CO",
  "_access_level": "READ_ONLY"
}
```

**Exit Codes**:
- `200`: Success
- `400`: Invalid product_id
- `401`: Unauthorized
- `404`: Product not found
- `500`: Server error

---

#### `list_inventory_products`
List all products in inventory with optional country filter.

**Input Schema**:
```json
{
  "country": "CO | US (optional)"
}
```

**Returns**:
```json
{
  "products": [ {...}, {...} ],
  "count": 150,
  "access_level": "READ_ONLY",
  "filters_applied": { "country": "CO" }
}
```

**Exit Codes**:
- `200`: Success
- `401`: Unauthorized
- `500`: Server error

---

## Error Responses

All tools return JSON with consistent error structure:

```json
{
  "error": "ERROR_CODE",
  "message": "Human-readable description",
  "exit_code": 400,
  "detail": "Additional context (optional)"
}
```

**Common error codes**:
- `UNAUTHORIZED` (401): Missing or invalid authentication token
- `FORBIDDEN` (403): Token valid but insufficient scope/permissions
- `NOT_FOUND` (404): Resource not found
- `VALIDATION_ERROR` (400): Invalid input (missing required fields, type mismatch, etc.)
- `INVALID_TRANSITION` (400): Invalid status transition for incidents
- `TIMEOUT` (504): Backend service did not respond within timeout
- `API_ERROR` (502+): Backend service returned an error
- `INTERNAL_ERROR` (500): Server-side error

## Security Considerations

### Principle of Least Privilege

Each tool declares its required scope:
- **Write operations** (`create_incident`, `update_incident_status`) require `incidents:write`
- **Read operations** (`get_incident`, `list_incidents`) require only `incidents:read`
- **Inventory reads** require `inventory:read` (never `inventory:write`)

The server does not expose write endpoints for inventory; it's read-only by design.

### Token Validation (MVP → Production)

**MVP Status**:
- Tokens are logged but not validated
- Full implementation in `auth.py` (TODO: Enable JWT validation with JWKS)

**Production Checklist**:
- [ ] Enable JWT signature verification against OIDC provider's JWKS endpoint
- [ ] Validate `iss` (issuer), `aud` (audience), `exp` (expiration) claims
- [ ] Check required scopes before tool execution
- [ ] Implement token caching/refresh strategy
- [ ] Log all authentication failures with reason

### Transport Security

- **Stdio**: Direct subprocess communication (safe if running within same process)
- **HTTP**: Requires TLS/HTTPS in production to protect bearer tokens

## Testing in MCP Playground

1. **Expose the server port** (if running in Codespaces):
   - Use port forwarding: expose port 3000 as public
   - Playground will access via `https://codespaces-forwarded-url:3000`

2. **Connect in Playground**:
   - Paste forwarded URL: `https://codespaces-username-id-3000.app.github.dev`
   - Provide auth method: Select "Bearer Token"
   - Paste a valid OAuth bearer token

3. **Test a tool**:
   ```
   Tool: list_incidents
   Input: { "status": "open" }
   ```

4. **Test write rejection on inventory**:
   - Attempt a POST/PATCH to `/api/inventory` (should fail)
   - `list_inventory_products` returns read-only flag
   - Response includes `"access_level": "READ_ONLY"`

## Implementation Notes

### File Structure

```
mcps/incidents_inventory_server/
├── __init__.py
├── requirements.txt
├── server.py           # MCP server entry point, tool implementations
├── auth.py             # OAuth/OIDC token validation (MVP ready)
├── client.py           # HTTP client for agent integration
└── README.md           # This file
```

### Logging

All tool invocations are logged with:
- Tool name
- Status (success/failure)
- Input summary (redacted auth tokens)
- Exit code

Logs go to stderr; MCP protocol traffic goes to stdout.

### Backend Integration

The server proxies all requests to configured backend services:
- **Incidents Manager**: `{MCP_INCIDENT_SERVICE_URL}/api/incidents/*`
- **Inventory**: `{MCP_INVENTORY_SERVICE_URL}/inventory/products*`

It does NOT:
- Cache data between requests
- Implement business logic (all validation/authorization is backend)
- Modify requests beyond auth header addition (future)

---

## Next Steps

1. **OAuth Integration**: Implement JWT validation with JWKS in `auth.py`
2. **HTTP Transport**: Wrap server with FastAPI for multi-client support
3. **Agent Migration**: Update agent to use `MCPClient` from `client.py`
4. **MCP Playground Testing**: Verify tools and auth flow end-to-end
5. **Monitoring**: Add metrics/traces for tool invocations

