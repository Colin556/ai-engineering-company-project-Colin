# MCP Server Implementation & Agent Migration Guide

## Overview

This document describes the complete MCP server implementation for Incidents Manager and Inventory access, along with the agent migration strategy to consume it via langchain-mcp-adapters.

---

## Part 1: MCP Server Implementation ✅

### Location
```
mcps/incidents_inventory_server/
├── server.py      # MCP server with 6 tools (Incidents: 4, Inventory: 2)
├── auth.py        # OAuth 2.0 / OIDC token validation framework
├── client.py      # HTTP client for agent integration  
├── requirements.txt
└── README.md      # Complete tool documentation
```

### Key Design Decisions

#### 1. Transport: Stdio vs. HTTP

**Decision**: Start with **stdio** for local embedding in agent.

**Rationale**:
- Agent runs in same process → no network latency
- MCP protocol over stdin/stdout → no additional infrastructure
- Later: Can wrap with FastAPI/Starlette for multi-client HTTP if needed

**Code**: `server.py` implements `run_stdio()` with `mcp.server.stdio`

#### 2. OAuth Authentication Structure

**Decision**: Bearer token validation with scope-based access control.

**Scope Mapping** (least privilege):
- `incidents:read` → `get_incident`, `list_incidents`
- `incidents:write` → `create_incident`, `update_incident_status`
- `inventory:read` → `get_inventory_product`, `list_inventory_products`

**Implementation**:
- Token extraction from MCP request headers
- Validation framework in `auth.py` (JWT JWKS validation can be enabled)
- All tool calls logged with auth status

**Code Locations**:
- `server.py`: Token passed via MCP protocol layer
- `auth.py`: `TokenValidator`, `AuthenticationMiddleware` classes
- `client.py`: HTTP client includes `Authorization` header

#### 3. Inventory Read-Only by Design

**Decision**: Server only implements GET operations; explicitly rejects writes.

**Implementation**:
- Server has only `get_inventory_product` and `list_inventory_products` tools
- No POST/PATCH/DELETE endpoints defined
- Responses include `"_access_level": "READ_ONLY"` metadata
- Backend inventory API has own write validation (`PATCH /inventory/products/{id}/stock` returns 403)

**Testing**: MCP Playground will confirm:
1. Inventory tools successfully retrieve data
2. Attempting to write to inventory fails with explicit error
3. Response metadata documents read-only nature

---

## Part 2: Agent Migration Strategy

### Current Agent Architecture

**File**: `services/api/agent_graph.py`

**Current Flow**:
```
validate_question
  ↓
lookup_incident_tool_node     ← Calls agent_tools.lookup_incident() directly
  ↓                             (Makes HTTP calls to incident service)
lookup_inventory_tool_node    ← Calls agent_tools.search_inventory_products() directly
  ↓
retrieve_context_node         ← RAG retrieval from Qdrant
  ↓
generate_answer_node          ← LLM answer generation
  ↓
END
```

### New Agent Architecture (Post-Migration)

```
validate_question
  ↓
lookup_incident_mcp_node      ← Calls MCP server via langchain-mcp-adapters
  ↓                             (MCP server calls incident service)
lookup_inventory_mcp_node     ← Calls MCP server via langchain-mcp-adapters
  ↓                             (MCP server calls inventory service)
retrieve_context_node         ← RAG (unchanged)
  ↓
generate_answer_node          ← LLM (unchanged)
  ↓
END
```

### Migration Steps

#### Step 1: Install langchain-mcp-adapters
```bash
pip install langchain-mcp-adapters
```

#### Step 2: Create MCP-based tool nodes

Replace `lookup_incident_tool_node` and `lookup_inventory_tool_node` in `agent_graph.py`:

```python
# OLD (direct API call):
def lookup_incident_tool_node(state: AgentState) -> AgentState:
    incident = lookup_incident(ticket_id, incident_service_url, incident_service_token)
    # ... direct HTTP call in agent_tools.lookup_incident()

# NEW (via MCP server):
async def lookup_incident_mcp_node(state: AgentState) -> AgentState:
    mcp_client = get_mcp_client(
        server_url="http://localhost:3000",  # or stdio connection
        token=state.get("incident_service_token")
    )
    incident_data = await mcp_client.get_incident(ticket_id)
    # ... MCP server calls incident API
```

#### Step 3: Update graph to use new nodes

```python
def build_rag_agent_graph():
    workflow = StateGraph(AgentState)
    
    # Remove old nodes
    # workflow.add_node("lookup_incident", lookup_incident_tool_node)
    # workflow.add_node("lookup_inventory", lookup_inventory_tool_node)
    
    # Add MCP-based nodes
    workflow.add_node("lookup_incident", lookup_incident_mcp_node)
    workflow.add_node("lookup_inventory", lookup_inventory_mcp_node)
    
    # Rest of graph unchanged
    # ...
```

#### Step 4: Update state to pass MCP server config

**Current**:
```python
class AgentState(TypedDict):
    incident_service_url: Optional[str]
    incident_service_token: Optional[str]
    # ...
```

**Add** (optional, if using stdio):
```python
class AgentState(TypedDict):
    mcp_server_url: Optional[str] = "http://localhost:3000"
    # For stdio: would need process reference instead
```

#### Step 5: Validate routing still works

Existing tests in `tests/pipelines/test_agent_graph.py` should pass without modification:
- RAG retrieval unchanged
- LLM generation unchanged
- Tool invocation signature changed, but state flow identical
- Conditional edges (`should_use_incident_tool`, `should_route_after_incident`) unchanged

---

## Part 3: Implementation Checklist

### MCP Server
- [x] Implement stdio transport with MCP SDK
- [x] Define 6 tools (4 Incidents, 2 Inventory read-only)
- [x] Implement tool request handler with error codes
- [x] Auth framework (OAuth bearer token + scopes)
- [x] Logging for traceability
- [x] Error handling (timeouts, validation, API errors)
- [x] Comprehensive documentation (README.md)

### Agent Migration
- [ ] Install langchain-mcp-adapters
- [ ] Create async tool node functions
- [ ] Update AgentState with MCP config
- [ ] Replace tool nodes in graph
- [ ] Remove old direct tool calls from agent_tools.py (or deprecate)
- [ ] Update test fixtures to use MCP client
- [ ] Verify all tests pass

### Testing
- [ ] Install MCP server dependencies: `pip install -r mcps/incidents_inventory_server/requirements.txt`
- [ ] Start MCP server: `python -m mcps.incidents_inventory_server.server`
- [ ] Test in MCP Playground (requires port forwarding from Codespaces)
- [ ] Verify complete tool flows (create, list, update incidents)
- [ ] Verify inventory returns read-only flag
- [ ] Test auth rejection (missing/invalid token)
- [ ] Run agent integration tests

---

## Detailed Design Decisions & Tradeoffs

### Decision 1: MCP Auth vs. FastMCP Built-In Auth

**Options**:
1. Use MCP Auth (OAuth 2.0 / OIDC spec-compliant)
2. Use FastMCP's built-in auth layer

**Chosen**: MCP Auth
**Reason**: 
- MCP Auth is protocol-standard, matches MCP authorization spec
- Interoperable: any MCP client (not just FastMCP) can authenticate
- Clearer separation: auth logic separate from server logic

**Code Impact**:
- `auth.py` implements OAuth/OIDC validation
- Tokens passed via MCP protocol layer (not custom headers)
- Production: Enable JWT validation with JWKS endpoint

---

### Decision 2: Read-Only Inventory by Design (not by convention)

**Options**:
1. Implement inventory tools but just omit write endpoints (hope devs don't add them)
2. Server-side validation: return 403 on any write attempt
3. Design: Don't implement write tools at all, mark responses as read-only

**Chosen**: Option 3 (Design)
**Reason**:
- **Explicit is better than implicit** (Zen of Python)
- Impossible to accidentally expose write capability
- Clear in MCP discovery: inventory tools have no write operations
- Easier to audit and document

**Implementation**:
- Server only defines GET-based tools
- No POST/PATCH/DELETE endpoints
- Responses marked: `"_access_level": "READ_ONLY"`
- Inventory backend enforces with 403 Forbidden on direct writes

---

### Decision 3: Stdio Transport for MVP

**Options**:
1. Stdio (direct subprocess communication)
2. HTTP (network API)

**Chosen**: Stdio for MVP, HTTP path documented for future
**Reason**:
- MVP scope: single agent consuming MCP server
- Stdio: simpler, no network config needed
- Future: HTTP trivial to add (wrap with FastAPI)

**Code**:
- `server.py`: `run_stdio()` with `mcp.server.stdio`
- `client.py`: HTTP client for when server becomes HTTP (future)

---

### Decision 4: Error Codes vs. HTTP Status Codes

**Options**:
1. Return HTTP status codes (200, 400, 404, etc.)
2. Return MCP-specific error codes
3. Both

**Chosen**: Both (in response JSON)
**Reason**:
- MCP protocol may use HTTP status codes
- Tools return JSON with both: `"error"` (MCP code), `"exit_code"` (HTTP status)
- Clear for client error handling

**Example**:
```json
{
  "error": "INVALID_TRANSITION",
  "message": "Status cannot go from resolved to in_progress",
  "exit_code": 400
}
```

---

## Security Analysis

### Threat Model

1. **Unauthenticated access**: ✅ Mitigated by bearer token requirement
2. **Invalid scope**: ✅ Scope validation per tool (framework ready, needs JWKS)
3. **Accidental write to inventory**: ✅ Mitigated by design (no write tools)
4. **Token exposure in logs**: ⚠️ Tokens logged (redact in production)
5. **Man-in-the-middle (HTTP)**: ⚠️ Requires TLS in production

### Production Checklist

- [ ] Enable JWT signature validation in `auth.py` (JWKS endpoint)
- [ ] Redact tokens from logs
- [ ] Use HTTPS for HTTP transport
- [ ] Implement token refresh strategy
- [ ] Add rate limiting / DDoS protection
- [ ] Audit access logs regularly

---

## Testing Strategy

### Unit Tests (MCP Server)

```python
# test_mcp_server.py
@pytest.mark.asyncio
async def test_create_incident_requires_auth():
    # Token missing → 401 UNAUTHORIZED
    
@pytest.mark.asyncio
async def test_create_incident_validates_category():
    # Invalid category → 400 VALIDATION_ERROR
    
@pytest.mark.asyncio
async def test_inventory_product_marked_readonly():
    # Response includes "_access_level": "READ_ONLY"
```

### Integration Tests (Agent + MCP)

```python
# test_agent_mcp_integration.py
@pytest.mark.asyncio
async def test_agent_queries_incident_via_mcp():
    # Agent question about ticket #123
    # → lookup_incident_mcp_node calls MCP server
    # → MCP server queries backend
    # → Response flows to generate node
    
@pytest.mark.asyncio
async def test_agent_mcp_routing_unchanged():
    # Existing test should pass without modification
    # (routing logic unchanged, only tool implementation changed)
```

### Manual Testing (MCP Playground)

1. Expose port 3000 from Codespaces
2. Connect to `https://codespaces-forwarded-url:3000`
3. Set auth method: "Bearer Token"
4. Test each tool:
   - `list_incidents` → Returns list
   - `create_incident` → Creates and returns ID
   - `update_incident_status` → Status changes
   - `get_inventory_product` → Marked READ_ONLY
   - `list_inventory_products` → Marked READ_ONLY

---

## File Manifest

### New Files Created

| File | Purpose | Key Classes/Functions |
|------|---------|----------------------|
| `mcps/incidents_inventory_server/__init__.py` | Package marker | - |
| `mcps/incidents_inventory_server/server.py` | MCP server entry point | `IncidentsInventoryServer` |
| `mcps/incidents_inventory_server/auth.py` | OAuth/OIDC validation | `TokenValidator`, `AuthenticationMiddleware` |
| `mcps/incidents_inventory_server/client.py` | HTTP client for agent | `MCPClient`, `IncidentInfo`, `InventoryInfo` |
| `mcps/incidents_inventory_server/requirements.txt` | Dependencies | `mcp`, `httpx`, `pydantic` |
| `mcps/incidents_inventory_server/README.md` | Tool documentation | (reference doc) |

### Modified Files (Next Phase)

| File | Changes |
|------|---------|
| `services/api/agent_graph.py` | Replace `lookup_incident_tool_node`, `lookup_inventory_tool_node` with MCP-based versions |
| `services/api/agent_tools.py` | Deprecate or remove `lookup_incident`, `search_inventory_products` |
| `services/api/pyproject.toml` | Add `langchain-mcp-adapters` dependency |
| `tests/pipelines/test_agent_graph.py` | Update fixtures to use MCP client |

---

## Rollout Plan

### Phase 1: MCP Server (This Task) ✅
- [x] Implement server with all tools
- [x] Auth framework
- [x] Documentation
- [x] Create this integration guide

### Phase 2: Agent Migration
- [ ] Install dependencies
- [ ] Create async tool nodes  
- [ ] Update graph
- [ ] Run tests
- [ ] Verify RAG + tools flow end-to-end

### Phase 3: Testing & Validation
- [ ] MCP Playground testing (port forwarding)
- [ ] Tool flow tests (each tool individually)
- [ ] Auth tests (missing token, invalid scope)
- [ ] Inventory read-only test (verify 403 on write)

### Phase 4: Production Hardening
- [ ] OAuth JWKS validation enabled
- [ ] Token redaction in logs
- [ ] TLS/HTTPS for HTTP transport (if used)
- [ ] Rate limiting / monitoring
- [ ] Deprecation of old direct tools

---

## Next Steps for Agent Integration

1. **Install dependencies**:
   ```bash
   pip install langchain-mcp-adapters
   pip install -r mcps/incidents_inventory_server/requirements.txt
   ```

2. **Start MCP server** (in background or separate terminal):
   ```bash
   python -m mcps.incidents_inventory_server.server
   ```

3. **Update agent** to use MCP client instead of direct calls
4. **Run agent tests** to verify routing unchanged
5. **Test in MCP Playground** with port forwarding
6. **Verify complete flows** (incident creation, inventory lookup, RAG still works)

---

## Questions & Troubleshooting

**Q**: Why stdio instead of HTTP?  
**A**: Simpler for MVP (single agent). HTTP is a documented future path.

**Q**: How do I test without MCP Playground?  
**A**: Use `MCPClient` directly in tests:
```python
from mcps.incidents_inventory_server.client import MCPClient
client = MCPClient(server_url="http://localhost:3000", token="...")
incident = await client.get_incident(123)
```

**Q**: What if the MCP server is down?  
**A**: Tool execution returns `"error": "TIMEOUT"` or `"error": "API_ERROR"`. Agent's `generate_answer` node will note the error in its response.

**Q**: Can I use this from other clients?  
**A**: Yes! MCP server is designed to be reusable. Any MCP client (Codebase Agents, Claude Desktop, etc.) can use it.

