# MCP Server Quick Start

This guide walks you through testing the MCP server with Incidents Manager and Inventory tools.

## Prerequisites

- Python 3.11+
- Access to running API backend (`http://localhost:8000`)
- For MCP Playground testing: GitHub Codespaces with port forwarding

## 1. Install Dependencies

```bash
# Install MCP server requirements
pip install -r mcps/incidents_inventory_server/requirements.txt

# Install langchain-mcp-adapters (for agent integration)
pip install langchain-mcp-adapters
```

## 2. Start the MCP Server (Stdio)

```bash
# In a background terminal or tmux session
python -m mcps.incidents_inventory_server.server
```

You should see:
```
2026-12-16 23:45:00 - mcps.incidents_inventory_server.server - INFO - Starting MCP server on stdio transport
```

## 3. Test with Python Client

```python
import asyncio
from mcps.incidents_inventory_server.client import MCPClient

async def test():
    # Create client (token optional for MVP)
    client = MCPClient(
        server_url="http://localhost:3000",
        token="your-bearer-token-here"
    )
    
    # Test incident tools
    result = await client.list_incidents(status="open")
    print(f"Open incidents: {result.get('count')}")
    
    # Create an incident
    incident = await client.create_incident(
        category="technical_issue",
        origin="email",
        branch="central",
        title="Test Issue"
    )
    print(f"Created incident #{incident.get('id')}")
    
    # Test inventory (read-only)
    products = await client.list_inventory_products(country="CO")
    print(f"Products in CO: {products.get('count')}")
    print(f"Access level: {products.get('access_level')}")
    
    await client.close()

asyncio.run(test())
```

## 4. Test in MCP Playground (Recommended)

### Step 4a: Expose Port (Codespaces)

If running in GitHub Codespaces, forward the MCP server port:

```bash
# Forward port 3000 (if using HTTP transport)
# Or use Codespaces port forwarding UI:
# - Open "Ports" tab in VS Code
# - Add port 3000
- Set visibility to "Public"
- Note the forwarded URL
```

### Step 4b: Convert Server to HTTP (Optional)

For MCP Playground, you need an HTTP endpoint. Create a wrapper:

```python
# mcps/incidents_inventory_server/http_server.py
from fastapi import FastAPI
from mcps.incidents_inventory_server.server import IncidentsInventoryServer
import uvicorn

app = FastAPI()
server = IncidentsInventoryServer()

@app.post("/mcp/tools/{tool_name}")
async def execute_tool(tool_name: str, arguments: dict):
    result = await server._handle_tool_call(tool_name, arguments)
    return json.loads(result)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=3000)
```

Then run:
```bash
python mcps/incidents_inventory_server/http_server.py
```

### Step 4c: Connect in MCP Playground

1. Go to [MCP Playground](https://modelcontextprotocol.io/playground)
2. Enter your Codespaces forwarded URL: `https://your-codespace-id-3000.app.github.dev`
3. Select auth method: "Bearer Token"
4. Paste token: `your-token-here` (or leave blank for MVP)
5. Click "Connect"

### Step 4d: Test Tools

Once connected, test each tool:

**List Incidents**:
```json
{
  "status": "open"
}
```
Expected: `{ "incidents": [...], "count": N }`

**Create Incident**:
```json
{
  "category": "technical_issue",
  "origin": "email",
  "branch": "central",
  "title": "Test from Playground"
}
```
Expected: `{ "id": N, "status": "open", ... }`

**Get Inventory Product**:
```json
{
  "product_id": 1
}
```
Expected: `{ "id": 1, "name": "...", "_access_level": "READ_ONLY" }`

**List Inventory Products**:
```json
{
  "country": "CO"
}
```
Expected: `{ "products": [...], "access_level": "READ_ONLY", "count": N }`

## 5. Verify Security Features

### Bearer Token Requirement

Test without token:
```python
client = MCPClient(server_url="http://localhost:3000", token=None)
result = await client.list_incidents()
# Should return: { "error": "UNAUTHORIZED", "message": "Authentication required..." }
```

### Inventory is Read-Only

Test that inventory responses are marked read-only:
```python
result = await client.get_inventory_product(1)
assert result.get("_access_level") == "READ_ONLY"

result = await client.list_inventory_products()
assert result.get("access_level") == "READ_ONLY"
```

## 6. Next: Agent Integration

Once MCP server is verified:

1. Update `services/api/agent_graph.py` to use `MCPClient`
2. Run agent tests: `pytest tests/pipelines/test_agent_graph.py`
3. Verify RAG + tools still work end-to-end

See `MCP_SERVER_IMPLEMENTATION.md` for detailed integration steps.

## Troubleshooting

### Server won't start

```bash
# Check dependencies
pip list | grep mcp
# Should see: mcp>=1.0.0

# Try verbose logging
MCP_LOG_LEVEL=DEBUG python -m mcps.incidents_inventory_server.server
```

### Cannot connect from Playground

```bash
# Verify port is accessible
curl -X GET http://localhost:3000/health  # If HTTP endpoint exists

# Check Codespaces port forwarding
# - Open VS Code's "Ports" tab
# - Confirm port 3000 is listed
# - Confirm visibility is "Public"
# - Copy the forwarded URL and use in Playground
```

### Tool returns error

Check the error code:
- `401`: Missing token
- `403`: Token valid but insufficient scope
- `404`: Resource not found
- `400`: Validation error (check input schema)
- `500`: Backend service error

## Architecture Diagram

```
MCP Playground / Client
    ↓
MCP Server (stdio or HTTP)
    ├─→ Incident Tool (create, get, update_status, list)
    │       ↓
    │   Incidents API (:8000/api/incidents/...)
    │
    └─→ Inventory Tool (get, list) [READ-ONLY]
            ↓
        Inventory API (:8000/inventory/products/...)
```

## Security Notes

- **MVP**: Tokens are logged but not validated against OIDC provider
- **Production**: Enable JWT validation in `auth.py` with JWKS endpoint
- **Transport**: Stdio is safe for local embedding; HTTP requires TLS/HTTPS
- **Inventory**: Read-only by design (no write tools defined)

## For More Details

- **Tool Schemas & Error Codes**: See `mcps/incidents_inventory_server/README.md`
- **Implementation & Design**: See `MCP_SERVER_IMPLEMENTATION.md`
- **Agent Integration**: See `MCP_SERVER_IMPLEMENTATION.md` Part 2

