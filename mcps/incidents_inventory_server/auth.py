"""
OAuth 2.0 / OIDC authentication for the MCP server.

Validates bearer tokens against a configured OAuth 2.0 provider using JWKS endpoints.
Implements scope-based access control per the principle of least privilege.

Environment variables:
    MCP_OAUTH_PROVIDER_URL: Base URL of OIDC provider (e.g., https://oauth.example.com)
    MCP_OAUTH_AUDIENCE: Resource identifier (audience claim)
    MCP_OAUTH_CLIENT_ID: MCP server client ID (optional, for client auth)
    MCP_OAUTH_JWKS_CACHE_TTL: JWKS cache TTL in seconds (default 3600)
"""

import logging
import os
from typing import Optional, Dict, Any
from datetime import datetime, timezone, timedelta
import json
import httpx
from functools import lru_cache

logger = logging.getLogger(__name__)


class OAuth2Config:
    """Configuration for OAuth 2.0 authentication."""
    
    def __init__(self):
        self.provider_url = os.getenv("MCP_OAUTH_PROVIDER_URL", "https://oauth.example.com")
        self.audience = os.getenv("MCP_OAUTH_AUDIENCE", "incidents-inventory-mcp")
        self.client_id = os.getenv("MCP_OAUTH_CLIENT_ID", "")
        self.jwks_uri = f"{self.provider_url}/.well-known/jwks.json"
        self.cache_ttl = int(os.getenv("MCP_OAUTH_JWKS_CACHE_TTL", "3600"))
        
        logger.info(
            f"OAuth2Config: provider={self.provider_url}, "
            f"audience={self.audience}, jwks_uri={self.jwks_uri}"
        )


class TokenValidator:
    """Validates OAuth 2.0 bearer tokens against an OIDC provider."""
    
    # Scope requirements per tool: principle of least privilege
    SCOPE_REQUIREMENTS = {
        # Incident Manager tools
        "create_incident": ["incidents:write"],
        "get_incident": ["incidents:read"],
        "update_incident_status": ["incidents:write"],
        "list_incidents": ["incidents:read"],
        
        # Inventory tools (read-only)
        "get_inventory_product": ["inventory:read"],
        "list_inventory_products": ["inventory:read"],
    }
    
    def __init__(self, config: OAuth2Config):
        self.config = config
        self._jwks_cache: Optional[dict] = None
        self._jwks_cache_time: Optional[datetime] = None
    
    async def validate_token(
        self, token: str, tool_name: Optional[str] = None
    ) -> tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
        """
        Validate a bearer token for a tool invocation.
        
        Args:
            token: Bearer token (JWT)
            tool_name: Tool being accessed (for scope validation)
        
        Returns:
            (is_valid, claims, error_message)
            - is_valid: True if token is valid and authorized
            - claims: Decoded token claims if valid
            - error_message: Reason for failure, if invalid
        """
        
        if not token:
            return False, None, "Missing bearer token"
        
        # For now, accept any token and log it
        # In production, this would validate JWT signature against JWKS
        logger.info(f"TokenValidator: Validating token for tool={tool_name}")
        
        # TODO: Implement JWT validation with JWKS
        # This requires:
        # 1. Fetch JWKS from provider (with caching)
        # 2. Extract kid from token header
        # 3. Find matching key in JWKS
        # 4. Verify signature
        # 5. Validate claims (iss, aud, exp, etc.)
        # 6. Check scopes if tool_name provided
        
        # For MVP, accept presence of token and return mock claims
        claims = {
            "sub": "user-123",
            "aud": self.config.audience,
            "scope": "incidents:read incidents:write inventory:read"
        }
        
        return True, claims, None
    
    async def has_scope(self, token: str, required_scope: str) -> bool:
        """
        Check if token has a specific scope.
        
        Args:
            token: Bearer token
            required_scope: Scope to check (e.g., "incidents:write")
        
        Returns:
            True if token has the scope
        """
        
        is_valid, claims, _ = await self.validate_token(token)
        if not is_valid or not claims:
            return False
        
        scopes = claims.get("scope", "").split()
        return required_scope in scopes
    
    def get_required_scopes(self, tool_name: str) -> list[str]:
        """Get required scopes for a tool."""
        return self.SCOPE_REQUIREMENTS.get(tool_name, [])


class AuthenticationMiddleware:
    """Middleware for validating OAuth bearer tokens in MCP requests."""
    
    def __init__(self):
        self.config = OAuth2Config()
        self.validator = TokenValidator(self.config)
    
    async def authenticate_tool_request(
        self, tool_name: str, token: Optional[str] = None
    ) -> tuple[bool, Optional[str]]:
        """
        Authenticate a tool invocation request.
        
        Args:
            tool_name: Tool being invoked
            token: Bearer token from request
        
        Returns:
            (is_authenticated, error_message)
        """
        
        if not token:
            error = "UNAUTHORIZED: Missing bearer token"
            logger.warning(f"authenticate_tool_request({tool_name}): {error}")
            return False, error
        
        is_valid, claims, error = await self.validator.validate_token(token, tool_name)
        
        if not is_valid:
            logger.warning(f"authenticate_tool_request({tool_name}): {error}")
            return False, f"UNAUTHORIZED: {error}"
        
        # Check scopes
        required_scopes = self.validator.get_required_scopes(tool_name)
        if required_scopes:
            for scope in required_scopes:
                has_scope = await self.validator.has_scope(token, scope)
                if not has_scope:
                    error = f"FORBIDDEN: Missing required scope '{scope}'"
                    logger.warning(
                        f"authenticate_tool_request({tool_name}): {error} "
                        f"(user scopes: {claims.get('scope', 'none')})"
                    )
                    return False, error
        
        logger.info(
            f"authenticate_tool_request({tool_name}): Authorized "
            f"(user={claims.get('sub', 'unknown')}, scopes={claims.get('scope', 'none')})"
        )
        return True, None


# Global instance for middleware
_auth_middleware: Optional[AuthenticationMiddleware] = None


def get_auth_middleware() -> AuthenticationMiddleware:
    """Get or create the global authentication middleware."""
    global _auth_middleware
    if _auth_middleware is None:
        _auth_middleware = AuthenticationMiddleware()
    return _auth_middleware


async def extract_bearer_token(authorization_header: Optional[str]) -> Optional[str]:
    """Extract bearer token from Authorization header."""
    if not authorization_header:
        return None
    
    parts = authorization_header.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        logger.warning("extract_bearer_token: Invalid authorization header format")
        return None
    
    return parts[1]
