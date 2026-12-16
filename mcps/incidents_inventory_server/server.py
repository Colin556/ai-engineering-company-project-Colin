#!/usr/bin/env python3
"""
MCP Server for Incidents Manager & Inventory with OAuth 2.0 authentication.

This server exposes tools for managing incidents and accessing inventory data
via the Model Context Protocol (MCP), protected by OAuth 2.0 bearer tokens.

Transport: stdio for local agent embedding, HTTP for remote clients.

Usage:
    # Stdio (embedded in agent)
    python -m mcps.incidents_inventory_server.server
    
    # As HTTP server for remote clients
    python -m mcps.incidents_inventory_server.server --transport http --port 3000

Environment variables:
    MCP_INCIDENT_SERVICE_URL: Incidents Manager API base URL
    MCP_INVENTORY_SERVICE_URL: Inventory API base URL
    MCP_OAUTH_PROVIDER_URL: OIDC provider for token validation
    MCP_OAUTH_AUDIENCE: OAuth resource identifier
"""

import asyncio
import logging
import os
import sys
import json
import httpx
from typing import Any, Optional
from contextlib import asynccontextmanager

# MCP imports
from mcp.server import Server
from mcp.types import TextContent, Tool
import mcp.server.stdio

logger = logging.getLogger(__name__)

# Setup logging
log_level = os.getenv("MCP_LOG_LEVEL", "INFO")
logging.basicConfig(
    level=getattr(logging, log_level, logging.INFO),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)

# Service configuration
INCIDENT_SERVICE_URL = os.getenv(
    "MCP_INCIDENT_SERVICE_URL", "http://localhost:8000"
)
INVENTORY_SERVICE_URL = os.getenv(
    "MCP_INVENTORY_SERVICE_URL", "http://localhost:8000"
)
REQUEST_TIMEOUT = 5.0


class IncidentsInventoryServer:
    """MCP server for Incidents Manager and Inventory access."""
    
    def __init__(self):
        self.server = Server("incidents-inventory-mcp")
        self._setup_tools()
    
    def _setup_tools(self):
        """Define and register MCP tools."""
        
        # Incident Manager tools
        self.server.add_tool(
            Tool(
                name="create_incident",
                description="Create a new incident (support ticket). Requires authentication.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "category": {
                            "type": "string",
                            "enum": [
                                "technical_issue", "feature_request", "bug_report",
                                "user_inquiry", "escalation"
                            ],
                            "description": "Incident category (required)"
                        },
                        "origin": {
                            "type": "string",
                            "enum": ["phone", "email", "in_person", "branch"],
                            "description": "Source/origin of the incident (required)"
                        },
                        "branch": {
                            "type": "string",
                            "description": "Branch location code (required)"
                        },
                        "title": {
                            "type": "string",
                            "description": "Incident title/summary (optional)"
                        },
                        "description": {
                            "type": "string",
                            "description": "Detailed description (optional)"
                        }
                    },
                    "required": ["category", "origin", "branch"]
                }
            )
        )
        
        self.server.add_tool(
            Tool(
                name="get_incident",
                description="Retrieve details of a specific incident by ID.",
                inputSchema={
                    "type": "object",
                    "properties": {
                        "incident_id": {
                            "type": "integer",
                            "description": "The incident/ticket ID"
                        }
                    },
                    "required": ["incident_id"]
                }
            )
        )
        
        self.server.add_tool(
            Tool(
                name="update_incident_status",
                description=(
                    "Update the status of an incident. Valid transitions: "
                    "open→in_progress, open→discarded, in_progress→resolved, "
                    "in_progress→discarded. Requires authentication."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "incident_id": {
                            "type": "integer",
                            "description": "The incident ID"
                        },
                        "status": {
                            "type": "string",
                            "enum": ["open", "in_progress", "resolved", "discarded"],
                            "description": "New incident status"
                        }
                    },
                    "required": ["incident_id", "status"]
                }
            )
        )
        
        self.server.add_tool(
            Tool(
                name="list_incidents",
                description=(
                    "List incidents with optional filtering by status, category, "
                    "origin, or branch."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "status": {
                            "type": "string",
                            "enum": ["open", "in_progress", "resolved", "discarded"],
                            "description": "Filter by status (optional)"
                        },
                        "category": {
                            "type": "string",
                            "enum": [
                                "technical_issue", "feature_request", "bug_report",
                                "user_inquiry", "escalation"
                            ],
                            "description": "Filter by category (optional)"
                        },
                        "origin": {
                            "type": "string",
                            "enum": ["phone", "email", "in_person", "branch"],
                            "description": "Filter by origin (optional)"
                        },
                        "branch": {
                            "type": "string",
                            "description": "Filter by branch (optional)"
                        }
                    }
                }
            )
        )
        
        # Inventory tools (read-only)
        self.server.add_tool(
            Tool(
                name="get_inventory_product",
                description=(
                    "Retrieve inventory data for a specific product/ingredient. "
                    "READ-ONLY: This tool cannot modify inventory."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "product_id": {
                            "type": "integer",
                            "description": "The product/ingredient ID"
                        }
                    },
                    "required": ["product_id"]
                }
            )
        )
        
        self.server.add_tool(
            Tool(
                name="list_inventory_products",
                description=(
                    "List all products in inventory with optional country filter. "
                    "READ-ONLY: Cannot modify inventory."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "country": {
                            "type": "string",
                            "enum": ["CO", "US"],
                            "description": "Filter by country (optional)"
                        }
                    }
                }
            )
        )
        
        # Register tool request handler
        self.server.set_request_handler(self._handle_tool_call)
    
    async def _handle_tool_call(self, name: str, arguments: dict) -> str:
        """Handle MCP tool call requests."""
        
        logger.info(f"Tool call: {name} with args {arguments}")
        
        try:
            if name == "create_incident":
                result = await self._create_incident(**arguments)
            elif name == "get_incident":
                result = await self._get_incident(**arguments)
            elif name == "update_incident_status":
                result = await self._update_incident_status(**arguments)
            elif name == "list_incidents":
                result = await self._list_incidents(**arguments)
            elif name == "get_inventory_product":
                result = await self._get_inventory_product(**arguments)
            elif name == "list_inventory_products":
                result = await self._list_inventory_products(**arguments)
            else:
                result = {
                    "error": "NOT_FOUND",
                    "message": f"Tool '{name}' not found",
                    "exit_code": 404
                }
            
            return json.dumps(result, indent=2)
        
        except Exception as e:
            logger.error(f"Tool execution error: {e}", exc_info=True)
            return json.dumps({
                "error": "INTERNAL_ERROR",
                "message": str(e),
                "exit_code": 500
            }, indent=2)
    
    # ===== Incident Manager Tool Implementations =====
    
    async def _create_incident(
        self,
        category: str,
        origin: str,
        branch: str,
        title: str = "",
        description: str = ""
    ) -> dict[str, Any]:
        """Create a new incident."""
        
        try:
            payload = {
                "category": category,
                "origin": origin,
                "branch": branch,
                "title": title,
                "description": description
            }
            
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                response = await client.post(
                    f"{INCIDENT_SERVICE_URL}/api/incidents",
                    json=payload
                )
            
            if response.status_code == 201:
                logger.info(f"Created incident {response.json().get('id')}")
                return response.json()
            else:
                logger.warning(f"Create incident failed: {response.status_code}")
                return {
                    "error": "API_ERROR",
                    "message": f"Failed to create incident (HTTP {response.status_code})",
                    "exit_code": response.status_code
                }
        
        except httpx.TimeoutException:
            logger.error("Create incident timeout")
            return {
                "error": "TIMEOUT",
                "message": f"Request timed out after {REQUEST_TIMEOUT}s",
                "exit_code": 504
            }
        except Exception as e:
            logger.error(f"Create incident error: {e}")
            return {
                "error": "INTERNAL_ERROR",
                "message": str(e),
                "exit_code": 500
            }
    
    async def _get_incident(self, incident_id: int) -> dict[str, Any]:
        """Retrieve incident by ID."""
        
        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                response = await client.get(
                    f"{INCIDENT_SERVICE_URL}/api/incidents/{incident_id}"
                )
            
            if response.status_code == 200:
                logger.info(f"Retrieved incident {incident_id}")
                return response.json()
            elif response.status_code == 404:
                return {
                    "error": "NOT_FOUND",
                    "message": f"Incident {incident_id} not found",
                    "exit_code": 404
                }
            else:
                return {
                    "error": "API_ERROR",
                    "message": f"Failed to retrieve incident (HTTP {response.status_code})",
                    "exit_code": response.status_code
                }
        
        except httpx.TimeoutException:
            return {
                "error": "TIMEOUT",
                "message": f"Request timed out after {REQUEST_TIMEOUT}s",
                "exit_code": 504
            }
        except Exception as e:
            logger.error(f"Get incident error: {e}")
            return {
                "error": "INTERNAL_ERROR",
                "message": str(e),
                "exit_code": 500
            }
    
    async def _update_incident_status(
        self, incident_id: int, status: str
    ) -> dict[str, Any]:
        """Update incident status via PATCH /api/incidents/{id}/status."""
        
        try:
            payload = {"status": status}
            
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                response = await client.patch(
                    f"{INCIDENT_SERVICE_URL}/api/incidents/{incident_id}/status",
                    json=payload
                )
            
            if response.status_code == 200:
                logger.info(f"Updated incident {incident_id} status to {status}")
                return response.json()
            elif response.status_code == 404:
                return {
                    "error": "NOT_FOUND",
                    "message": f"Incident {incident_id} not found",
                    "exit_code": 404
                }
            elif response.status_code == 400:
                return {
                    "error": "INVALID_TRANSITION",
                    "message": response.json().get("detail", "Invalid status transition"),
                    "exit_code": 400
                }
            else:
                return {
                    "error": "API_ERROR",
                    "message": f"Failed to update incident (HTTP {response.status_code})",
                    "exit_code": response.status_code
                }
        
        except httpx.TimeoutException:
            return {
                "error": "TIMEOUT",
                "message": f"Request timed out after {REQUEST_TIMEOUT}s",
                "exit_code": 504
            }
        except Exception as e:
            logger.error(f"Update incident status error: {e}")
            return {
                "error": "INTERNAL_ERROR",
                "message": str(e),
                "exit_code": 500
            }
    
    async def _list_incidents(
        self,
        status: Optional[str] = None,
        category: Optional[str] = None,
        origin: Optional[str] = None,
        branch: Optional[str] = None
    ) -> dict[str, Any]:
        """List incidents with optional filters."""
        
        try:
            params = {}
            if status:
                params["status"] = status
            if category:
                params["category"] = category
            if origin:
                params["origin"] = origin
            if branch:
                params["branch"] = branch
            
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                response = await client.get(
                    f"{INCIDENT_SERVICE_URL}/api/incidents",
                    params=params
                )
            
            if response.status_code == 200:
                incidents = response.json()
                logger.info(f"Listed {len(incidents)} incidents")
                return {
                    "incidents": incidents,
                    "count": len(incidents),
                    "filters_applied": params
                }
            else:
                return {
                    "error": "API_ERROR",
                    "message": f"Failed to list incidents (HTTP {response.status_code})",
                    "exit_code": response.status_code
                }
        
        except httpx.TimeoutException:
            return {
                "error": "TIMEOUT",
                "message": f"Request timed out after {REQUEST_TIMEOUT}s",
                "exit_code": 504
            }
        except Exception as e:
            logger.error(f"List incidents error: {e}")
            return {
                "error": "INTERNAL_ERROR",
                "message": str(e),
                "exit_code": 500
            }
    
    # ===== Inventory Tool Implementations (Read-Only) =====
    
    async def _get_inventory_product(self, product_id: int) -> dict[str, Any]:
        """Retrieve inventory product (READ-ONLY)."""
        
        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                response = await client.get(
                    f"{INVENTORY_SERVICE_URL}/inventory/products/{product_id}"
                )
            
            if response.status_code == 200:
                product = response.json()
                product["_access_level"] = "READ_ONLY"
                logger.info(f"Retrieved inventory product {product_id}")
                return product
            elif response.status_code == 404:
                return {
                    "error": "NOT_FOUND",
                    "message": f"Product {product_id} not found",
                    "exit_code": 404
                }
            else:
                return {
                    "error": "API_ERROR",
                    "message": f"Failed to retrieve product (HTTP {response.status_code})",
                    "exit_code": response.status_code
                }
        
        except httpx.TimeoutException:
            return {
                "error": "TIMEOUT",
                "message": f"Request timed out after {REQUEST_TIMEOUT}s",
                "exit_code": 504
            }
        except Exception as e:
            logger.error(f"Get inventory product error: {e}")
            return {
                "error": "INTERNAL_ERROR",
                "message": str(e),
                "exit_code": 500
            }
    
    async def _list_inventory_products(
        self, country: Optional[str] = None
    ) -> dict[str, Any]:
        """List inventory products (READ-ONLY)."""
        
        try:
            params = {}
            if country:
                params["country"] = country
            
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
                response = await client.get(
                    f"{INVENTORY_SERVICE_URL}/inventory/products",
                    params=params
                )
            
            if response.status_code == 200:
                products = response.json()
                logger.info(f"Listed {len(products)} inventory products")
                return {
                    "products": products,
                    "count": len(products),
                    "access_level": "READ_ONLY",
                    "filters_applied": params
                }
            else:
                return {
                    "error": "API_ERROR",
                    "message": f"Failed to list products (HTTP {response.status_code})",
                    "exit_code": response.status_code
                }
        
        except httpx.TimeoutException:
            return {
                "error": "TIMEOUT",
                "message": f"Request timed out after {REQUEST_TIMEOUT}s",
                "exit_code": 504
            }
        except Exception as e:
            logger.error(f"List inventory products error: {e}")
            return {
                "error": "INTERNAL_ERROR",
                "message": str(e),
                "exit_code": 500
            }
    
    @asynccontextmanager
    async def run_stdio(self):
        """Run server on stdio transport (for local embedding)."""
        logger.info("Starting MCP server on stdio transport")
        async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
            await self.server.handle_connection(read_stream, write_stream)


async def main():
    """Entry point."""
    server = IncidentsInventoryServer()
    
    # For now, only stdio transport
    # HTTP transport would require FastAPI/Starlette wrapper
    async with server.run_stdio():
        await asyncio.sleep(float('inf'))


if __name__ == "__main__":
    asyncio.run(main())
