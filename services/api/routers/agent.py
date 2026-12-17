"""
FastAPI router for LangGraph-based RAG agent.

Exposes POST /agent/query endpoint that uses the explicit, traceable
LangGraph agent instead of the monolithic query() function.
"""

import os
from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException, Depends
from fastapi.security import OAuth2PasswordBearer
from typing import Optional
import logging

from agent_graph import run_rag_agent

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent", tags=["agent"])

_optional_oauth = OAuth2PasswordBearer(tokenUrl="auth/login", auto_error=False)


def optional_user_id(token: Optional[str] = Depends(_optional_oauth)) -> Optional[str]:
    """
    Identity that authorizes memory. Taken ONLY from a valid bearer token, never from the
    request body, so one user cannot read, confirm or poison another user's memory.
    Anonymous callers get the stateless agent (no recall, no proposals).
    """
    if not token:
        return None
    from core import decode_access_token
    claims = decode_access_token(token)
    return str(claims["sub"]) if claims and claims.get("sub") else None


class AgentQueryRequest(BaseModel):
    """Request body for agent query."""
    question: str = Field(..., description="Natural language question about company operations")
    session_id: Optional[str] = Field(
        default=None, description="Conversation id. At most one memory proposal is pending per session.")


class TraceEntry(BaseModel):
    """Single entry in the execution trace."""
    node: str = Field(..., description="Name of the node that executed")
    timestamp: str = Field(..., description="ISO 8601 timestamp when the node ran")
    input_summary: dict = Field(..., description="Summary of inputs to the node")
    output_summary: dict = Field(..., description="Summary of outputs from the node")
    decision: str = Field(default=None, description="Routing decision made by the node (if applicable)")
    error: str = Field(default=None, description="Error message if the node failed")


class AgentQueryResponse(BaseModel):
    """Response body for agent query."""
    answer: str = Field(..., description="AI-generated answer from the knowledge base")
    nodes_executed: list[str] = Field(..., description="List of nodes that executed in order")
    trace: list[TraceEntry] = Field(..., description="Detailed execution trace")
    context_chunks_count: int = Field(..., description="Number of chunks retrieved from knowledge base")
    memory: Optional[dict] = Field(
        default=None, description="Memory activity this turn: {proposal_id, outcome} (pending|approved|edited|rejected|discarded)")


@router.post(
    "/query",
    response_model=AgentQueryResponse,
    summary="Query using LangGraph agent"
)
async def agent_query(
    request: AgentQueryRequest, user_id: Optional[str] = Depends(optional_user_id)
) -> AgentQueryResponse:
    """
    Query the knowledge base using the LangGraph agent.
    
    The agent follows an explicit flow: validate → retrieve → (generate | no_context) → END
    Every execution produces a detailed trace showing which nodes ran and their decisions.
    
    Args:
        request: Contains the user's question
    
    Returns:
        AgentQueryResponse: Answer plus trace showing decision flow
    
    Raises:
        HTTPException: If configuration is missing or agent execution fails
    """
    try:
        # Get configuration from environment
        collection_name = os.getenv("RAG_COLLECTION_NAME", "brasaland-knowledge")
        embedding_api_url = os.getenv("EMBEDDING_API_URL")
        embedding_api_key = os.getenv("EMBEDDING_API_KEY")
        generation_api_url = os.getenv("GENERATION_API_URL")
        generation_api_key = os.getenv("GENERATION_API_KEY")
        model_id = os.getenv("GENERATION_MODEL_ID", "meta-llama/Llama-2-7b-chat-hf")
        
        if not embedding_api_url:
            raise ValueError("EMBEDDING_API_URL not configured")
        if not generation_api_url:
            raise ValueError("GENERATION_API_URL not configured")
        
        # Run the agent
        final_state = run_rag_agent(
            question=request.question,
            collection_name=collection_name,
            embedding_api_url=embedding_api_url,
            embedding_api_key=embedding_api_key,
            generation_api_url=generation_api_url,
            generation_api_key=generation_api_key,
            model_id=model_id,
            user_id=user_id,
            session_id=f"{user_id}:{request.session_id}" if user_id and request.session_id else user_id,
        )
        
        # Build response
        return AgentQueryResponse(
            answer=final_state["answer"],
            nodes_executed=final_state["nodes_executed"],
            trace=final_state["trace"],
            context_chunks_count=len(final_state.get("context_chunks", [])),
            memory=final_state.get("memory_status"),
        )
    
    except ValueError as e:
        logger.error(f"Configuration error: {e}")
        raise HTTPException(status_code=400, detail=f"Configuration error: {str(e)}")
    except Exception as e:
        logger.error(f"Agent execution failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Agent execution failed: {str(e)}")


@router.get("/health", summary="Health check for agent service")
async def agent_health():
    """Check if agent graph is compiled and operational."""
    try:
        from agent_graph import get_compiled_graph
        graph = get_compiled_graph()
        return {
            "status": "ok",
            "agent_compiled": True,
            "graph_type": "LangGraph StateGraph"
        }
    except Exception as e:
        logger.error(f"Agent health check failed: {e}")
        return {
            "status": "error",
            "agent_compiled": False,
            "error": str(e)
        }
