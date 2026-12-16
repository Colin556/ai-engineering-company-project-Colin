"""
FastAPI router for RAG knowledge base queries.

Exposes POST /knowledge/query endpoint that returns AI-generated answers
based on the company knowledge base.
"""

import os
from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException, Depends

from rag_pipeline import query, get_qdrant_client


router = APIRouter(prefix="/knowledge", tags=["knowledge-base"])


class KnowledgeQueryRequest(BaseModel):
    """Request body for knowledge base query."""
    question: str = Field(..., description="Natural language question about company operations")


class KnowledgeQueryResponse(BaseModel):
    """Response body for knowledge base query."""
    answer: str = Field(..., description="AI-generated answer from the knowledge base")


@router.post("/query", response_model=KnowledgeQueryResponse, summary="Query the knowledge base")
async def knowledge_query(request: KnowledgeQueryRequest) -> KnowledgeQueryResponse:
    """
    Query the Brasaland knowledge base and get an AI-generated answer.

    The answer is generated from retrieved context using a large language model.
    Raw chunks are never returned directly to the client.

    Args:
        request: Contains the user's question

    Returns:
        KnowledgeQueryResponse: Contains the generated answer

    Raises:
        HTTPException: If retrieval or generation fails
    """
    try:
        # Get configuration from environment
        qdrant_client = get_qdrant_client()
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

        # Query the knowledge base
        answer = query(
            question=request.question,
            qdrant_client=qdrant_client,
            collection_name=collection_name,
            embedding_api_url=embedding_api_url,
            embedding_api_key=embedding_api_key,
            generation_api_url=generation_api_url,
            generation_api_key=generation_api_key,
            k=5,
            min_score=0.4,
            model_id=model_id
        )

        return KnowledgeQueryResponse(answer=answer)

    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Configuration error: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Query failed: {str(e)}")


@router.get("/health", summary="Health check for RAG service")
async def health_check():
    """Check if RAG service and Qdrant are available."""
    try:
        client = get_qdrant_client()
        collections = client.get_collections()
        collection_count = len(collections.collections)
        return {
            "status": "ok",
            "qdrant_connected": True,
            "collections": collection_count
        }
    except Exception as e:
        return {
            "status": "error",
            "qdrant_connected": False,
            "error": str(e)
        }
