"""
Tools for the LangGraph agent: incident lookup, inventory lookup, etc.

Each tool:
1. Reads from real backend services (not simulated data)
2. Has explicit timeout (3-5 seconds)
3. Has fallback path if service unavailable
4. Never mutates data (read-only GET operations)
5. Returns typed contract (matches what the generate node expects)
"""

import logging
import os
from typing import Optional
from datetime import datetime
import httpx

logger = logging.getLogger(__name__)

# Timeouts
INCIDENT_LOOKUP_TIMEOUT = 5.0  # seconds
INVENTORY_LOOKUP_TIMEOUT = 5.0  # seconds


# ============================================================================
# Tool: Support Ticket (Incident) Lookup
# ============================================================================

class IncidentInfo:
    """Typed output for incident lookup tool."""
    def __init__(self, ticket_id: int, status: str, category: str, source: str, 
                 created_at: str, updated_at: str, description: str = ""):
        self.ticket_id = ticket_id
        self.status = status
        self.category = category
        self.source = source  # e.g., "phone", "email", "in_person"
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
    
    def __str__(self) -> str:
        return (
            f"Ticket #{self.ticket_id}: {self.category.replace('_', ' ').title()} | "
            f"Status: {self.status} | Source: {self.source} | "
            f"Updated: {self.updated_at}"
        )


def lookup_incident(ticket_id: int, incident_service_url: str, auth_token: str = "") -> Optional[IncidentInfo]:
    """
    Lookup a single incident by ID from the incident manager service.
    
    Args:
        ticket_id: The incident ID to lookup
        incident_service_url: Base URL of the incident manager (e.g., http://localhost:8000)
        auth_token: Optional JWT token for authentication
    
    Returns:
        IncidentInfo if found, None if not found or service error
    """
    if not incident_service_url:
        logger.warning("incident_service_url not configured; cannot lookup ticket")
        return None
    
    try:
        url = f"{incident_service_url}/api/incidents/{ticket_id}"
        headers = {}
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
        
        with httpx.Client(timeout=INCIDENT_LOOKUP_TIMEOUT) as client:
            response = client.get(url, headers=headers)
        
        if response.status_code == 404:
            logger.info(f"Incident {ticket_id} not found")
            return None
        
        if response.status_code != 200:
            logger.warning(f"Incident lookup failed: {response.status_code} {response.text}")
            return None
        
        data = response.json()
        return IncidentInfo(
            ticket_id=data["id"],
            status=data.get("status", "unknown"),
            category=data.get("category", "unknown"),
            source=data.get("origin", "unknown"),
            created_at=data.get("created_at", ""),
            updated_at=data.get("updated_at", ""),
            description=data.get("description", "")
        )
    
    except httpx.TimeoutException:
        logger.error(f"Incident lookup timed out (>{INCIDENT_LOOKUP_TIMEOUT}s) for ticket {ticket_id}")
        return None
    except httpx.RequestError as e:
        logger.error(f"Incident lookup network error for ticket {ticket_id}: {e}")
        return None
    except Exception as e:
        logger.error(f"Incident lookup error for ticket {ticket_id}: {e}")
        return None


def search_incidents(filters: dict, incident_service_url: str, auth_token: str = "") -> list[IncidentInfo]:
    """
    Search incidents with filters (status, category, origin, branch).
    
    Args:
        filters: Dict with keys like {"status": "open", "category": "technical_issue"}
        incident_service_url: Base URL of the incident manager
        auth_token: Optional JWT token
    
    Returns:
        List of matching incidents
    """
    if not incident_service_url:
        logger.warning("incident_service_url not configured; cannot search incidents")
        return []
    
    try:
        url = f"{incident_service_url}/api/incidents"
        headers = {}
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
        
        with httpx.Client(timeout=INCIDENT_LOOKUP_TIMEOUT) as client:
            response = client.get(url, params=filters, headers=headers)
        
        if response.status_code != 200:
            logger.warning(f"Incident search failed: {response.status_code}")
            return []
        
        incidents = []
        for data in response.json():
            incidents.append(IncidentInfo(
                ticket_id=data["id"],
                status=data.get("status", "unknown"),
                category=data.get("category", "unknown"),
                source=data.get("origin", "unknown"),
                created_at=data.get("created_at", ""),
                updated_at=data.get("updated_at", "")
            ))
        return incidents
    
    except httpx.TimeoutException:
        logger.error(f"Incident search timed out (>{INCIDENT_LOOKUP_TIMEOUT}s)")
        return []
    except httpx.RequestError as e:
        logger.error(f"Incident search network error: {e}")
        return []
    except Exception as e:
        logger.error(f"Incident search error: {e}")
        return []


# ============================================================================
# Tool: Inventory Lookup
# ============================================================================

class InventoryInfo:
    """Typed output for inventory lookup tool."""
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
    
    def __str__(self) -> str:
        return (
            f"Product: {self.name} | Category: {self.category} | "
            f"Stock: {self.current_stock} {self.unit} | Country: {self.country}"
        )


def lookup_inventory_product(product_id: int, inventory_service_url: str, 
                            auth_token: str = "") -> Optional[InventoryInfo]:
    """
    Lookup a single product by ID from the inventory manager service.
    
    Args:
        product_id: The ingredient/product ID
        inventory_service_url: Base URL of the inventory manager
        auth_token: Optional JWT token
    
    Returns:
        InventoryInfo if found, None if not found or service error
    """
    if not inventory_service_url:
        logger.warning("inventory_service_url not configured; cannot lookup inventory")
        return None
    
    try:
        url = f"{inventory_service_url}/inventory/products/{product_id}"
        headers = {}
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
        
        with httpx.Client(timeout=INVENTORY_LOOKUP_TIMEOUT) as client:
            response = client.get(url, headers=headers)
        
        if response.status_code == 404:
            logger.info(f"Product {product_id} not found in inventory")
            return None
        
        if response.status_code != 200:
            logger.warning(f"Inventory lookup failed: {response.status_code}")
            return None
        
        data = response.json()
        return InventoryInfo(
            product_id=data["id"],
            name=data.get("name", "unknown"),
            category=data.get("category", "unknown"),
            current_stock=float(data.get("current_stock", 0)),
            unit=data.get("unit", "unit"),
            country=data.get("country", "unknown")
        )
    
    except httpx.TimeoutException:
        logger.error(f"Inventory lookup timed out (>{INVENTORY_LOOKUP_TIMEOUT}s) for product {product_id}")
        return None
    except httpx.RequestError as e:
        logger.error(f"Inventory lookup network error for product {product_id}: {e}")
        return None
    except Exception as e:
        logger.error(f"Inventory lookup error for product {product_id}: {e}")
        return None


def search_inventory_products(country: Optional[str] = None, 
                             inventory_service_url: str = "", 
                             auth_token: str = "") -> list[InventoryInfo]:
    """
    Search products in inventory, optionally filtered by country.
    
    Args:
        country: Optional country filter ("CO" or "US")
        inventory_service_url: Base URL of the inventory manager
        auth_token: Optional JWT token
    
    Returns:
        List of products
    """
    if not inventory_service_url:
        logger.warning("inventory_service_url not configured; cannot search inventory")
        return []
    
    try:
        url = f"{inventory_service_url}/inventory/products"
        headers = {}
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
        
        params = {}
        if country:
            params["country"] = country
        
        with httpx.Client(timeout=INVENTORY_LOOKUP_TIMEOUT) as client:
            response = client.get(url, params=params, headers=headers)
        
        if response.status_code != 200:
            logger.warning(f"Inventory search failed: {response.status_code}")
            return []
        
        products = []
        for data in response.json():
            products.append(InventoryInfo(
                product_id=data["id"],
                name=data.get("name", "unknown"),
                category=data.get("category", "unknown"),
                current_stock=float(data.get("current_stock", 0)),
                unit=data.get("unit", "unit"),
                country=data.get("country", "unknown")
            ))
        return products
    
    except httpx.TimeoutException:
        logger.error(f"Inventory search timed out (>{INVENTORY_LOOKUP_TIMEOUT}s)")
        return []
    except httpx.RequestError as e:
        logger.error(f"Inventory search network error: {e}")
        return []
    except Exception as e:
        logger.error(f"Inventory search error: {e}")
        return []
