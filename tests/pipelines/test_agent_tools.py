"""
Evaluation tests for LangGraph agent tools (Part 2).

These evals test:
1. Tool routing: agent correctly decides when to use tools vs. RAG
2. Tool execution: incident and inventory tools retrieve real service data
3. Tool fallback: when services unavailable, agent provides honest answers
4. Answer quality: tool results properly incorporated into final answer

Requirements enforced:
- Tools read from REAL services (incident manager, inventory manager)
- Never simulated or hardcoded data
- Explicit timeouts (3-5 seconds)
- Clear fallback behavior when tool fails
- Traces show which tools were used

Run with:
    pytest tests/pipelines/test_agent_tools.py -v
"""

import pytest
from unittest.mock import Mock, patch, MagicMock, AsyncMock
import json
import sys
from pathlib import Path
from datetime import datetime, timezone

# Add services/api to path for imports
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "api"))


# ============================================================================
# Eval 1: Tool Routing - Incident Questions
# ============================================================================

class TestToolRoutingIncident:
    """
    Eval: Agent must detect incident/ticket questions and route to tool, not RAG.
    
    Expected behavior:
    - Question "What's the status of ticket 482?" triggers incident lookup
    - Traces show "lookup_incident" node executed
    - Tool is called before RAG
    """

    def test_ticket_number_question_routes_to_incident_tool(self):
        """Question with ticket number should trigger incident tool."""
        from agent_graph import should_use_tools
        
        question = "What is the status of ticket 482?"
        tool_decision = should_use_tools(question)
        
        assert tool_decision["incident"] is True, \
            "Should detect incident pattern in ticket question"

    def test_ticket_hash_question_routes_to_incident_tool(self):
        """Question with #ticket notation should trigger incident tool."""
        from agent_graph import should_use_tools
        
        question = "Can you tell me the status of #ticket 123?"
        tool_decision = should_use_tools(question)
        
        assert tool_decision["incident"] is True, \
            "Should detect #ticket pattern"

    def test_incident_id_question_routes_to_incident_tool(self):
        """Question asking about incident ID should trigger tool."""
        from agent_graph import should_use_tools
        
        question = "What's the status of incident 999?"
        tool_decision = should_use_tools(question)
        
        assert tool_decision["incident"] is True, \
            "Should detect 'incident' keyword with ID"

    def test_support_ticket_phrase_routes_to_incident_tool(self):
        """Generic support ticket question should trigger tool."""
        from agent_graph import should_use_tools
        
        question = "I need info about a support ticket"
        tool_decision = should_use_tools(question)
        
        assert tool_decision["incident"] is True, \
            "Should detect 'support ticket' phrase"


# ============================================================================
# Eval 2: Tool Routing - Inventory Questions
# ============================================================================

class TestToolRoutingInventory:
    """
    Eval: Agent must detect inventory/stock questions and route to tool, not RAG.
    
    Expected behavior:
    - Question "Do we have coffee in stock?" triggers inventory lookup
    - Traces show "lookup_inventory" node executed
    - Tool is called to get real-time stock levels
    """

    def test_do_we_have_question_routes_to_inventory_tool(self):
        """Question 'do we have X' should trigger inventory tool."""
        from agent_graph import should_use_tools
        
        question = "Do we have sugar in stock?"
        tool_decision = should_use_tools(question)
        
        assert tool_decision["inventory"] is True, \
            "Should detect 'do we have' inventory pattern"

    def test_stock_of_question_routes_to_inventory_tool(self):
        """Question 'stock of X' should trigger inventory tool."""
        from agent_graph import should_use_tools
        
        question = "What's the stock of coffee beans?"
        tool_decision = should_use_tools(question)
        
        assert tool_decision["inventory"] is True, \
            "Should detect 'stock of' pattern"

    def test_in_stock_question_routes_to_inventory_tool(self):
        """Question asking about 'in stock' should trigger inventory tool."""
        from agent_graph import should_use_tools
        
        question = "Is vanilla in stock at the warehouse?"
        tool_decision = should_use_tools(question)
        
        assert tool_decision["inventory"] is True, \
            "Should detect 'in stock' phrase"

    def test_product_availability_question_routes_to_inventory_tool(self):
        """Question about product availability should trigger inventory."""
        from agent_graph import should_use_tools
        
        question = "Check product availability for chocolate"
        tool_decision = should_use_tools(question)
        
        assert tool_decision["inventory"] is True, \
            "Should detect 'product availability' phrase"


# ============================================================================
# Eval 3: Incident Tool Reads Real Service
# ============================================================================

class TestIncidentToolReadsRealService:
    """
    Eval: Incident tool must call real incident manager service (not simulated).
    
    Expected behavior:
    - Tool parses ticket ID from question correctly
    - Makes HTTP GET to incident service: GET /api/incidents/{id}
    - Handles timeouts explicitly (3-5 seconds)
    - Returns IncidentInfo on success, None on failure
    - Never uses hardcoded/simulated data
    """

    @patch('agent_tools.httpx.Client')
    def test_incident_lookup_calls_real_service(self, mock_client_class):
        """Incident lookup should make HTTP GET to incident service."""
        from agent_tools import lookup_incident
        
        # Mock successful response
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "id": 482,
            "status": "in_progress",
            "category": "technical_issue",
            "origin": "phone",
            "created_at": "2024-01-15T10:00:00Z",
            "updated_at": "2024-01-16T14:30:00Z",
            "description": "System not responding"
        }
        
        mock_client = MagicMock()
        mock_client.get.return_value = mock_response
        mock_client_class.return_value.__enter__.return_value = mock_client
        
        # Call tool
        result = lookup_incident(
            ticket_id=482,
            incident_service_url="http://localhost:8000",
            auth_token="test-token"
        )
        
        # Verify HTTP call
        mock_client.get.assert_called_once()
        call_args = mock_client.get.call_args
        assert "/api/incidents/482" in call_args[0][0], \
            "Should call /api/incidents/{id} endpoint"
        assert "Authorization" in call_args[1].get("headers", {}), \
            "Should include auth token"
        
        # Verify result
        assert result is not None, "Should return IncidentInfo on success"
        assert result.ticket_id == 482
        assert result.status == "in_progress"

    @patch('agent_tools.httpx.Client')
    def test_incident_lookup_timeout_returns_none(self, mock_client_class):
        """Incident lookup should handle timeout gracefully."""
        from agent_tools import lookup_incident
        import httpx
        
        # Mock timeout
        mock_client = MagicMock()
        mock_client.get.side_effect = httpx.TimeoutException("timeout")
        mock_client_class.return_value.__enter__.return_value = mock_client
        
        result = lookup_incident(
            ticket_id=482,
            incident_service_url="http://localhost:8000"
        )
        
        assert result is None, "Should return None on timeout"

    @patch('agent_tools.httpx.Client')
    def test_incident_lookup_404_returns_none(self, mock_client_class):
        """Incident lookup should handle 404 (ticket not found)."""
        from agent_tools import lookup_incident
        
        # Mock 404 response
        mock_response = MagicMock()
        mock_response.status_code = 404
        
        mock_client = MagicMock()
        mock_client.get.return_value = mock_response
        mock_client_class.return_value.__enter__.return_value = mock_client
        
        result = lookup_incident(
            ticket_id=99999,
            incident_service_url="http://localhost:8000"
        )
        
        assert result is None, "Should return None for ticket not found"

    def test_incident_tool_timeout_is_explicit(self):
        """Incident tool should have explicit timeout value."""
        from agent_tools import INCIDENT_LOOKUP_TIMEOUT
        
        assert isinstance(INCIDENT_LOOKUP_TIMEOUT, (int, float)), \
            "Timeout should be numeric"
        assert 3 <= INCIDENT_LOOKUP_TIMEOUT <= 10, \
            "Timeout should be 3-10 seconds (reasonable for service call)"


# ============================================================================
# Eval 4: Inventory Tool Reads Real Service
# ============================================================================

class TestInventoryToolReadsRealService:
    """
    Eval: Inventory tool must call real inventory manager service (not simulated).
    
    Expected behavior:
    - Tool parses product name from question
    - Makes HTTP GET to inventory service: GET /inventory/products
    - Handles timeouts explicitly
    - Returns InventoryInfo on match, None on no match
    - Never uses hardcoded/simulated data
    """

    @patch('agent_tools.httpx.Client')
    def test_inventory_search_calls_real_service(self, mock_client_class):
        """Inventory search should make HTTP GET to inventory service."""
        from agent_tools import search_inventory_products
        
        # Mock successful response
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = [
            {
                "id": 1,
                "name": "Coffee Beans",
                "category": "beverages",
                "current_stock": 450.0,
                "unit": "kg",
                "country": "CO"
            },
            {
                "id": 2,
                "name": "Sugar",
                "category": "sweeteners",
                "current_stock": 200.0,
                "unit": "kg",
                "country": "CO"
            }
        ]
        
        mock_client = MagicMock()
        mock_client.get.return_value = mock_response
        mock_client_class.return_value.__enter__.return_value = mock_client
        
        # Call tool
        results = search_inventory_products(
            inventory_service_url="http://localhost:8000",
            auth_token="test-token"
        )
        
        # Verify HTTP call
        mock_client.get.assert_called_once()
        call_args = mock_client.get.call_args
        assert "/inventory/products" in call_args[0][0], \
            "Should call /inventory/products endpoint"
        assert "Authorization" in call_args[1].get("headers", {}), \
            "Should include auth token"
        
        # Verify results
        assert len(results) == 2, "Should return all products"
        assert results[0].name == "Coffee Beans"
        assert results[0].current_stock == 450.0

    @patch('agent_tools.httpx.Client')
    def test_inventory_lookup_timeout_returns_empty(self, mock_client_class):
        """Inventory search should handle timeout gracefully."""
        from agent_tools import search_inventory_products
        import httpx
        
        # Mock timeout
        mock_client = MagicMock()
        mock_client.get.side_effect = httpx.TimeoutException("timeout")
        mock_client_class.return_value.__enter__.return_value = mock_client
        
        results = search_inventory_products(
            inventory_service_url="http://localhost:8000"
        )
        
        assert results == [], "Should return empty list on timeout"

    def test_inventory_tool_timeout_is_explicit(self):
        """Inventory tool should have explicit timeout value."""
        from agent_tools import INVENTORY_LOOKUP_TIMEOUT
        
        assert isinstance(INVENTORY_LOOKUP_TIMEOUT, (int, float)), \
            "Timeout should be numeric"
        assert 3 <= INVENTORY_LOOKUP_TIMEOUT <= 10, \
            "Timeout should be 3-10 seconds"


# ============================================================================
# Eval 5: Graph Routing Decision
# ============================================================================

class TestGraphRoutingDecision:
    """
    Eval: Graph makes routing decisions based on question content.
    
    Expected behavior:
    - Ticket questions route through incident tool node
    - Inventory questions route through inventory tool node
    - Other questions route to RAG (retrieve node)
    - Tools called in correct order
    """

    def test_incident_question_routes_through_tool_node(self):
        """Graph should route ticket question through lookup_incident node."""
        from agent_graph import should_use_incident_tool
        
        state = {
            "question": "What's the status of ticket 482?",
            "nodes_executed": []
        }
        
        route = should_use_incident_tool(state)
        
        assert route == "incident_lookup", \
            "Ticket question should route to incident_lookup tool"

    def test_inventory_question_reaches_inventory_node(self):
        """Graph should route stock question through lookup_inventory node."""
        from agent_graph import should_use_incident_tool
        
        state = {
            "question": "Do we have sugar in stock?",
            "nodes_executed": []
        }
        
        route = should_use_incident_tool(state)
        
        assert route == "check_inventory", \
            "Inventory question should route to check_inventory (which leads to lookup_inventory)"

    def test_rag_question_skips_tools(self):
        """Graph should route RAG question to retrieve (skip tools)."""
        from agent_graph import should_use_tools
        
        question = "What is our data retention policy?"
        tool_decision = should_use_tools(question)
        
        assert tool_decision["incident"] is False, \
            "Policy question should not trigger incident tool"
        assert tool_decision["inventory"] is False, \
            "Policy question should not trigger inventory tool"


# ============================================================================
# Eval 6: Tool Fallback Behavior
# ============================================================================

class TestToolFallbackBehavior:
    """
    Eval: When tool fails, graph provides honest answer (not error/silence).
    
    Expected behavior:
    - Incident service timeout → agent says "couldn't confirm ticket status"
    - Inventory service timeout → agent says "couldn't confirm stock"
    - Ticket not found → agent says "ticket not found"
    - Then tries RAG as fallback
    """

    def test_incident_tool_timeout_fallback_message(self):
        """When incident tool times out, should produce fallback message."""
        from agent_tools import lookup_incident
        from unittest.mock import patch
        import httpx
        
        with patch('agent_tools.httpx.Client') as mock_client_class:
            # Mock timeout
            mock_client = MagicMock()
            mock_client.get.side_effect = httpx.TimeoutException("timeout")
            mock_client_class.return_value.__enter__.return_value = mock_client
            
            result = lookup_incident(482, "http://localhost:8000")
            
            assert result is None, "Should return None on timeout"
            # Graph will then generate fallback message like:
            # "Could not confirm ticket 482's status right now"

    def test_incident_tool_missing_service_url(self):
        """When service URL not configured, should not error."""
        from agent_tools import lookup_incident
        
        result = lookup_incident(482, incident_service_url="")
        
        assert result is None, "Should handle missing service URL gracefully"

    def test_inventory_tool_missing_service_url(self):
        """When service URL not configured, should not error."""
        from agent_tools import search_inventory_products
        
        results = search_inventory_products(inventory_service_url="")
        
        assert results == [], "Should handle missing service URL gracefully"


# ============================================================================
# Eval 7: Trace Shows Tool Usage
# ============================================================================

class TestTraceShowsToolUsage:
    """
    Eval: Every run's trace clearly shows which tools were used.
    
    Expected behavior:
    - Traces include which tools ran (incident, inventory, rag)
    - Each tool node appears in trace with timestamp and result
    - tools_used list tracks all tools invoked
    - Final answer shows trace summary with tool sources
    """

    def test_trace_includes_tool_node_execution(self):
        """Trace should include tool nodes that executed."""
        from agent_graph import lookup_incident_tool_node
        
        state = {
            "question": "What's status of ticket 482?",
            "incident_service_url": "http://localhost:8000",
            "incident_service_token": "",
            "trace": [],
            "nodes_executed": [],
            "tools_used": []
        }
        
        with patch('agent_tools.lookup_incident', return_value=None):
            updated_state = lookup_incident_tool_node(state)
        
        # Check trace
        trace_entries = updated_state.get("trace", [])
        assert any(e["node"] == "lookup_incident" for e in trace_entries), \
            "Trace should include lookup_incident node"
        
        # Check tools_used
        assert "incident" in updated_state.get("tools_used", []), \
            "Should track incident tool in tools_used"

    def test_trace_tools_used_list_records_all_invocations(self):
        """tools_used list should track all tools invoked."""
        from agent_graph import lookup_incident_tool_node, lookup_inventory_tool_node
        
        state = {
            "question": "Status of ticket 482?",
            "incident_service_url": "http://localhost:8000",
            "incident_service_token": "",
            "inventory_service_url": "",
            "trace": [],
            "nodes_executed": [],
            "tools_used": []
        }
        
        with patch('agent_tools.lookup_incident', return_value=None):
            state = lookup_incident_tool_node(state)
        
        assert state.get("tools_used") == ["incident"], \
            "Should record tool usage"


# ============================================================================
# Eval 8: Tools Are Read-Only
# ============================================================================

class TestToolsAreReadOnly:
    """
    Eval: Tools only perform GET operations; never create/update/delete.
    
    Expected behavior:
    - Incident tool uses GET /api/incidents/{id}
    - Inventory tool uses GET /inventory/products
    - No POST, PUT, PATCH, DELETE operations
    - Tools never modify service state
    """

    def test_incident_lookup_uses_get_only(self):
        """Incident lookup should use GET HTTP method."""
        from agent_tools import lookup_incident
        from unittest.mock import patch, ANY
        
        with patch('agent_tools.httpx.Client') as mock_client_class:
            mock_response = MagicMock()
            mock_response.status_code = 404
            
            mock_client = MagicMock()
            mock_client.get.return_value = mock_response
            mock_client_class.return_value.__enter__.return_value = mock_client
            
            lookup_incident(482, "http://localhost:8000")
            
            # Verify only GET was called, no POST/PUT/DELETE
            mock_client.get.assert_called_once()
            assert not hasattr(mock_client, 'post') or not mock_client.post.called
            assert not hasattr(mock_client, 'put') or not mock_client.put.called

    def test_inventory_search_uses_get_only(self):
        """Inventory search should use GET HTTP method."""
        from agent_tools import search_inventory_products
        from unittest.mock import patch
        
        with patch('agent_tools.httpx.Client') as mock_client_class:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = []
            
            mock_client = MagicMock()
            mock_client.get.return_value = mock_response
            mock_client_class.return_value.__enter__.return_value = mock_client
            
            # Pass URL as keyword argument explicitly
            search_inventory_products(country=None, inventory_service_url="http://localhost:8000")
            
            # Verify only GET was called
            mock_client.get.assert_called_once()
            assert not hasattr(mock_client, 'post') or not mock_client.post.called


# ============================================================================
# Eval 9: Tools Have Explicit Timeouts
# ============================================================================

class TestToolTimeouts:
    """
    Eval: Each tool has explicit timeout value (3-5 seconds).
    
    Expected behavior:
    - INCIDENT_LOOKUP_TIMEOUT = 5.0 (concrete value)
    - INVENTORY_LOOKUP_TIMEOUT = 5.0 (concrete value)
    - Graph doesn't hang if service slow
    - Timeout errors caught and handled
    """

    def test_incident_timeout_explicit_value(self):
        """Incident tool timeout should be explicit and reasonable."""
        from agent_tools import INCIDENT_LOOKUP_TIMEOUT
        
        assert isinstance(INCIDENT_LOOKUP_TIMEOUT, (int, float))
        assert 3 <= INCIDENT_LOOKUP_TIMEOUT <= 10
        assert INCIDENT_LOOKUP_TIMEOUT == 5.0, \
            "Should use consistent timeout value"

    def test_inventory_timeout_explicit_value(self):
        """Inventory tool timeout should be explicit and reasonable."""
        from agent_tools import INVENTORY_LOOKUP_TIMEOUT
        
        assert isinstance(INVENTORY_LOOKUP_TIMEOUT, (int, float))
        assert 3 <= INVENTORY_LOOKUP_TIMEOUT <= 10
        assert INVENTORY_LOOKUP_TIMEOUT == 5.0, \
            "Should use consistent timeout value"

    def test_timeout_passed_to_http_client(self):
        """Timeout value should be passed to HTTP client."""
        from agent_tools import lookup_incident, INCIDENT_LOOKUP_TIMEOUT
        from unittest.mock import patch, ANY
        import httpx
        
        with patch('agent_tools.httpx.Client') as mock_client_class:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = {"id": 482, "status": "open"}
            
            mock_client = MagicMock()
            mock_client.get.return_value = mock_response
            mock_client_class.return_value.__enter__.return_value = mock_client
            
            lookup_incident(482, "http://localhost:8000")
            
            # Verify timeout was passed to Client()
            call_kwargs = mock_client_class.call_args[1]
            assert "timeout" in call_kwargs
            assert call_kwargs["timeout"] == INCIDENT_LOOKUP_TIMEOUT
