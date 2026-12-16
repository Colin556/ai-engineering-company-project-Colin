# MCP Server: Execution Guide

## 🎯 Objective

Migrate the LangGraph agent from calling Incidents Manager directly to consuming it via an MCP server protected by OAuth, while keeping inventory access read-only by design.

## ✅ Phase 1 Complete: MCP Server Implementation

### What Was Built

**MCP Server Package**: `mcps/incidents_inventory_server/`

6 tools exposed:
- **Incidents Manager** (4 tools):
  - `create_incident`: Create support tickets
  - `get_incident`: Retrieve ticket by ID
  - `update_incident_status`: Change ticket status (with valid transitions)
  - `list_incidents`: List with optional filters

- **Inventory** (2 tools, READ-ONLY):
  - `get_inventory_product`: Query product stock (read-only)
  - `list_inventory_products`: List products by country (read-only)

**Security**:
- OAuth 2.0 bearer token requirement (framework ready for JWKS)
- Scope-based access control per tool
- Read-only inventory enforced by design (no write tools)

**Documentation**:
- Tool schemas with examples
- Error codes and exit status
- Security model
- Testing guide
- Architecture & design decisions

### Files Created

```
mcps/incidents_inventory_server/
├── server.py              (20KB) - MCP server, tool implementations
├── auth.py                (7KB)  - OAuth/OIDC framework
├── client.py              (8KB)  - HTTP client for agent integration
├── requirements.txt       - MCP, httpx, pydantic
├── README.md              (9KB)  - Tool reference
└── QUICKSTART.md          (6KB)  - Testing guide

Root-level documentation:
├── MCP_SERVER_IMPLEMENTATION.md   (14KB) - Design & migration strategy
├── MCP_SERVER_COMPLETE.md         (10KB) - Implementation summary
└── MCP_EXECUTION_GUIDE.md         (this file)
```

---

## 🔧 Phase 2: Agent Migration (Next)

### What Needs to Change

**Goal**: Replace agent's direct tool calls with MCP server via langchain-mcp-adapters

**Files to modify**:
1. `services/api/agent_graph.py`
   - Replace `lookup_incident_tool_node()` → async version using MCPClient
   - Replace `lookup_inventory_tool_node()` → async version using MCPClient

2. `services/api/agent_tools.py`
   - Deprecate or remove `lookup_incident()`, `search_inventory_products()`
   - Keep reading for reference (or delete if fully migrated)

3. `services/api/pyproject.toml`
   - Add dependency: `langchain-mcp-adapters`

4. `tests/pipelines/test_agent_graph.py`
   - Update fixtures if needed (but routing logic unchanged)

---

## 📋 Execution Steps

### Step 1: Install Dependencies

```bash
# Install MCP server dependencies
pip install -r mcps/incidents_inventory_server/requirements.txt

# Install agent integration library
pip install langchain-mcp-adapters
```

### Step 2: Start MCP Server

```bash
# In a background terminal or tmux
python -m mcps.incidents_inventory_server.server
```

You should see:
```
2026-12-16 23:45:00 - __main__ - INFO - Starting MCP server on stdio transport
```

### Step 3: Test MCP Server Standalone

```python
# test_mcp_standalone.py
import asyncio
from mcps.incidents_inventory_server.client import MCPClient

async def test():
    client = MCPClient(server_url="http://localhost:3000")
    
    # Test incidents
    incidents = await client.list_incidents(status="open")
    print(f"✓ Listed {incidents.get('count')} incidents")
    
    # Test inventory (verify read-only)
    products = await client.list_inventory_products(country="CO")
    assert products.get("access_level") == "READ_ONLY"
    print(f"✓ Inventory is read-only: {products.get('access_level')}")
    
    await client.close()

asyncio.run(test())
```

### Step 4: Update Agent Graph

**Before** (`services/api/agent_graph.py`):
```python
def lookup_incident_tool_node(state: AgentState) -> AgentState:
    # Calls lookup_incident() from agent_tools.py directly
    incident = lookup_incident(ticket_id, incident_service_url, incident_service_token)
    # ...
```

**After**:
```python
async def lookup_incident_mcp_node(state: AgentState) -> AgentState:
    # Calls MCP server instead
    mcp_client = get_mcp_client(
        server_url=state.get("mcp_server_url", "http://localhost:3000"),
        token=state.get("incident_service_token")
    )
    
    # Extract ticket ID from question (unchanged logic)
    q_lower = state.get("question", "").lower()
    match = re.search(r'ticket\s+#?(\d+)|incident\s+#?(\d+)', q_lower)
    if not match:
        # ... error handling
        return state
    
    ticket_id = int(match.group(1) or match.group(2))
    
    # Call MCP server instead of direct API
    incident_data = await mcp_client.get_incident(ticket_id)
    
    if incident_data.get("error"):
        result = incident_data.get("message")
    else:
        result = json.dumps(incident_data)
    
    state["incident_lookup_result"] = result
    # ... rest unchanged
    return state
```

**Key Changes**:
- Function becomes `async`
- Uses `MCPClient` instead of `lookup_incident()` function
- Error handling remains the same
- State updates identical

### Step 5: Update Graph Build

```python
# In build_rag_agent_graph():

workflow = StateGraph(AgentState)

# Replace:
# workflow.add_node("lookup_incident", lookup_incident_tool_node)
# With:
workflow.add_node("lookup_incident", lookup_incident_mcp_node)

# (Same for inventory)
# workflow.add_node("lookup_inventory", lookup_inventory_mcp_node)

# Rest of graph construction unchanged
```

### Step 6: Verify Tests Pass

```bash
# Run agent graph tests
pytest tests/pipelines/test_agent_graph.py -v

# Should all pass without changes (routing logic unchanged)
```

### Step 7: Test End-to-End

```python
# test_agent_e2e.py
import asyncio
from services.api.agent_graph import get_compiled_graph

async def test_agent():
    graph = get_compiled_graph()
    
    # Test with incident question
    state = {
        "question": "What is the status of ticket #42?",
        "collection_name": "brasaland-knowledge",
        "embedding_api_url": "http://localhost:8000",
        "generation_api_url": "http://localhost:8000",
        "model_id": "meta-llama/Llama-2-7b-chat-hf",
        "mcp_server_url": "http://localhost:3000",  # NEW: MCP server URL
        "incident_service_token": "your-token",      # Auth
        # ... other state
    }
    
    result = await graph.ainvoke(state)
    
    assert result.get("answer")
    assert "ticket" in result.get("answer", "").lower()
    print(f"✓ Agent responded with: {result['answer'][:100]}...")

asyncio.run(test_agent())
```

---

## 🧪 Testing Strategy

### Unit Tests (MCP Server)

Already included in server:
- Tool request handlers
- Error responses
- Input validation

```bash
# To add tests:
# tests/test_mcp_server.py
pytest tests/test_mcp_server.py
```

### Integration Tests (Agent + MCP)

```python
# tests/pipelines/test_agent_mcp_integration.py

@pytest.mark.asyncio
async def test_agent_queries_incident_via_mcp():
    """Agent question about incident should route to MCP server."""
    graph = get_compiled_graph()
    
    # Mock MCP server or use real one
    state = {
        "question": "What's the status of ticket #1?",
        "mcp_server_url": "http://localhost:3000",
        # ... other state
    }
    
    result = await graph.ainvoke(state)
    
    # Verify incident lookup happened
    assert "lookup_incident" in result.get("nodes_executed", [])
    # Verify RAG still works
    assert "retrieve_context" in result.get("nodes_executed", [])
    # Verify answer generated
    assert result.get("answer")

@pytest.mark.asyncio
async def test_agent_mcp_routing_unchanged():
    """Routing logic should be identical."""
    # Existing tests should pass without modification
    # Only tool implementation changed, not routing
```

### Manual Testing (MCP Playground)

See `mcps/incidents_inventory_server/QUICKSTART.md` for detailed steps.

---

## 🔐 Security Checklist

- [ ] Bearer token passed to MCP server
- [ ] Token validation enabled (MVP: logged; Production: JWKS)
- [ ] Inventory tools return read-only flag
- [ ] No write operations on inventory
- [ ] Error messages don't leak credentials
- [ ] Logging redacts auth tokens
- [ ] TLS enabled for HTTP transport (if used)

---

## 📊 Rollout Plan

### Phase 1: MCP Server (✅ COMPLETE)
- [x] Implement server with all tools
- [x] Auth framework
- [x] Complete documentation
- [x] Ready for testing

### Phase 2: Agent Migration (← YOU ARE HERE)
- [ ] Install dependencies
- [ ] Create async tool nodes
- [ ] Update graph builder
- [ ] Run agent tests
- [ ] Verify RAG + tools work end-to-end

### Phase 3: Testing & Validation
- [ ] Unit tests pass
- [ ] Integration tests pass
- [ ] MCP Playground testing
- [ ] Tool flows verified
- [ ] Auth verified (token requirement, scope checks)
- [ ] Inventory read-only verified

### Phase 4: Cleanup
- [ ] Deprecate old direct tool calls
- [ ] Remove agent_tools functions (or mark as deprecated)
- [ ] Update documentation
- [ ] Commit to main branch

---

## 🚀 Expected Outcomes

### After Migration
- Agent still works identically (same questions get same answers)
- Incidents Manager calls now routed through MCP server
- Inventory access still read-only (now enforced at server)
- Future: Can add more MCP clients without touching agent code
- Future: Can upgrade/replace backend without updating agent

### Benefits
1. **Reusability**: MCP server usable by any MCP client
2. **Loose Coupling**: Agent doesn't depend on backend API details
3. **Security**: Centralized auth/scope management
4. **Scalability**: Can run MCP server separately from agent
5. **Testability**: Easier to mock/test MCP interactions

---

## 🔧 Troubleshooting

### MCP Server Won't Start
```bash
# Check dependencies
python -c "import mcp; print('✓ mcp installed')"

# Check imports
python -c "from mcps.incidents_inventory_server.server import IncidentsInventoryServer; print('✓ imports work')"

# Verbose logging
MCP_LOG_LEVEL=DEBUG python -m mcps.incidents_inventory_server.server
```

### Agent Tests Fail
- Verify MCP server is running
- Check token is passed to MCPClient
- Verify backend API is accessible
- Check agent state has `mcp_server_url`

### "Tool not found" error
- Server may have crashed; restart it
- Check tool name in state matches server tool names
- Verify server logs for errors

---

## 📞 Support

For questions or issues:
1. Check `MCP_SERVER_IMPLEMENTATION.md` for design details
2. Check `mcps/incidents_inventory_server/README.md` for tool schemas
3. Check `mcps/incidents_inventory_server/QUICKSTART.md` for testing
4. Enable `MCP_LOG_LEVEL=DEBUG` for detailed logs

---

## 🎓 Key Files for Reference

- **Server implementation**: `mcps/incidents_inventory_server/server.py`
- **Auth framework**: `mcps/incidents_inventory_server/auth.py`
- **Agent client**: `mcps/incidents_inventory_server/client.py`
- **Design doc**: `MCP_SERVER_IMPLEMENTATION.md`
- **Tool reference**: `mcps/incidents_inventory_server/README.md`

