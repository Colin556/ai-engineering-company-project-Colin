"""
MCP Client wrapper for the LangGraph agent to access Incidents Manager and Inventory
via the MCP server instead of calling them directly.

This module provides a client that:
1. Connects to the MCP server (stdio or HTTP)
2. Handles OAuth bearer token passing
3. Provides tool execution methods matching the agent's interface
4. Logs all tool invocations for traceability

Usage:
    client = MCPClient(server_url="http://localhost:3000", token="eyJ...")
    incident = await client.get_incident(123)
    products = await client.list_inventory_products()
"""

import logging
import json
from typing import Optional, Any
import httpx

logger = logging.getLogger(__name__)


class MCPClient:
    """
    Client for executing tools on the MCP server.
    
    Supports both HTTP (for remote/multiple clients) and stdio (for local embedding)
    transports. For the agent, HTTP is simpler.
    """
    
    def __init__(
        self,
        server_url: str = "http://localhost:3000",
        token: Optional[str] = None,
        timeout: float = 10.0
    ):
        """
        Initialize MCP client.
        
        Args:
            server_url: Base URL of MCP server (e.g., http://localhost:3000)
            token: OAuth bearer token for authentication
            timeout: Request timeout in seconds
        """
        self.server_url = server_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.http_client = httpx.AsyncClient(timeout=timeout)
    
    def _get_headers(self) -> dict[str, str]:
        """Get HTTP headers including authorization if token is present."""
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers
    
    async def _call_tool(self, tool_name: str, **kwargs) -> dict[str, Any]:
        """
        Call a tool on the MCP server via HTTP POST.
        
        Args:
            tool_name: Name of the tool to invoke
            **kwargs: Tool arguments
        
        Returns:
            Tool result (dict)
        """
        
        url = f"{self.server_url}/mcp/tools/{tool_name}"
        headers = self._get_headers()
        payload = kwargs
        
        logger.info(
            f"MCPClient: Invoking {tool_name} on {self.server_url}, "
            f"auth={'yes' if self.token else 'no'}"
        )
        
        try:
            response = await self.http_client.post(url, json=payload, headers=headers)
            
            if response.status_code == 200:
                result = response.json()
                logger.info(f"MCPClient: {tool_name} succeeded")
                return result
            elif response.status_code == 401:
                logger.error(f"MCPClient: {tool_name} unauthorized (token invalid?)")
                return {
                    "error": "UNAUTHORIZED",
                    "message": "Authentication failed. Check token."
                }
            elif response.status_code == 403:
                logger.error(f"MCPClient: {tool_name} forbidden (scope insufficient?)")
                return {
                    "error": "FORBIDDEN",
                    "message": "Insufficient permissions for this tool."
                }
            else:
                logger.error(f"MCPClient: {tool_name} HTTP {response.status_code}")
                return {
                    "error": "SERVER_ERROR",
                    "status": response.status_code,
                    "detail": response.text[:200]
                }
        
        except httpx.TimeoutException:
            logger.error(f"MCPClient: {tool_name} timeout")
            return {
                "error": "TIMEOUT",
                "message": f"Request timed out after {self.timeout}s"
            }
        except Exception as e:
            logger.error(f"MCPClient: {tool_name} error: {e}")
            return {
                "error": "CLIENT_ERROR",
                "message": str(e)
            }
    
    # ===== Incident Manager Tools =====
    
    async def create_incident(
        self,
        category: str,
        origin: str,
        branch: str,
        title: str = "",
        description: str = ""
    ) -> dict[str, Any]:
        """Create a new incident."""
        return await self._call_tool(
            "create_incident",
            category=category,
            origin=origin,
            branch=branch,
            title=title,
            description=description
        )
    
    async def get_incident(self, incident_id: int) -> dict[str, Any]:
        """Get incident details by ID."""
        return await self._call_tool("get_incident", incident_id=incident_id)
    
    async def update_incident_status(
        self, incident_id: int, status: str
    ) -> dict[str, Any]:
        """Update incident status."""
        return await self._call_tool(
            "update_incident_status",
            incident_id=incident_id,
            status=status
        )
    
    async def list_incidents(
        self,
        status: Optional[str] = None,
        category: Optional[str] = None,
        origin: Optional[str] = None,
        branch: Optional[str] = None
    ) -> dict[str, Any]:
        """List incidents with optional filters."""
        kwargs = {}
        if status:
            kwargs["status"] = status
        if category:
            kwargs["category"] = category
        if origin:
            kwargs["origin"] = origin
        if branch:
            kwargs["branch"] = branch
        
        return await self._call_tool("list_incidents", **kwargs)
    
    # ===== Inventory Tools (Read-Only) =====
    
    async def get_inventory_product(self, product_id: int) -> dict[str, Any]:
        """Get inventory product (READ-ONLY)."""
        return await self._call_tool("get_inventory_product", product_id=product_id)
    
    async def list_inventory_products(
        self, country: Optional[str] = None
    ) -> dict[str, Any]:
        """List inventory products (READ-ONLY)."""
        kwargs = {}
        if country:
            kwargs["country"] = country
        
        return await self._call_tool("list_inventory_products", **kwargs)
    
    async def close(self):
        """Close the HTTP client."""
        await self.http_client.aclose()


class IncidentInfo:
    """Wrapper to maintain compatibility with existing agent interface."""
    
    def __init__(self, ticket_id: int, status: str, category: str, source: str,
                 created_at: str, updated_at: str, description: str = ""):
        self.ticket_id = ticket_id
        self.status = status
        self.category = category
        self.source = source
        self.created_at = created_at
        self.updated_at = updated_at
        self.description = description
    
    def to_dict(self) -> dict:
        return {
            "ticket_id": self.ticket_id,
            "status": self.status,
            "category": self.category,
            "source": self.source,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "description": self.description,
        }


class InventoryInfo:
    """Wrapper to maintain compatibility with existing agent interface."""
    
    def __init__(self, product_id: int, name: str, category: str,
                 current_stock: float, unit: str, country: str):
        self.product_id = product_id
        self.name = name
        self.category = category
        self.current_stock = current_stock
        self.unit = unit
        self.country = country
    
    def to_dict(self) -> dict:
        return {
            "product_id": self.product_id,
            "name": self.name,
            "category": self.category,
            "current_stock": self.current_stock,
            "unit": self.unit,
            "country": self.country,
        }


# Global MCP client instance
_mcp_client: Optional[MCPClient] = None


def get_mcp_client(
    server_url: str = "http://localhost:3000",
    token: Optional[str] = None
) -> MCPClient:
    """Get or create the global MCP client."""
    global _mcp_client
    if _mcp_client is None:
        _mcp_client = MCPClient(server_url=server_url, token=token)
    return _mcp_client
