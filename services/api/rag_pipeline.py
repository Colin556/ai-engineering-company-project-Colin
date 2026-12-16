"""
RAG Query Pipeline: Retrieval and generation.

This module provides the retrieval and generation functions for answering
questions using the Brasaland knowledge base.

Responsibilities:
- retrieve(): Search Qdrant for relevant chunks by vector similarity
- generate_answer(): Assemble prompt and call generation LLM
- query(): Orchestrate both steps into a user-facing interface
"""

import os
from typing import Optional

from qdrant_client import QdrantClient
import requests


def retrieve(
    query_text: str,
    qdrant_client: QdrantClient,
    collection_name: str = "brasaland-knowledge",
    embedding_api_url: str = None,
    embedding_api_key: str = None,
    k: int = 5,
    min_score: float = 0.4
) -> list[dict]:
    """
    Search Qdrant for the top-k most similar chunks to the query.

    Filters out results below min_score threshold and returns only surviving chunks.

    Args:
        query_text: The user's question
        qdrant_client: Connected QdrantClient
        collection_name: Qdrant collection to search
        embedding_api_url: URL of embedding service
        embedding_api_key: API key for embedding service
        k: Number of top results to retrieve
        min_score: Minimum cosine similarity threshold (0-1)

    Returns:
        list[dict]: Chunk payloads of relevant results, ordered by similarity
                   Each dict includes: text, source_document, section, company, language, chunk_index
    """
    from rag_setup import embed_text_via_api

    # Embed the query using the same API as indexing
    if embedding_api_url:
        query_vector = embed_text_via_api(query_text, embedding_api_url, embedding_api_key)
    else:
        raise ValueError("embedding_api_url is required")

    # Search Qdrant
    search_result = qdrant_client.search(
        collection_name=collection_name,
        query_vector=query_vector,
        limit=k,
        score_threshold=min_score
    )

    # Extract payloads from results
    results = []
    for scored_point in search_result:
        results.append({
            **scored_point.payload,
            'score': scored_point.score  # Include similarity score for debugging
        })

    return results


def generate_answer(
    question: str,
    context_chunks: list[dict],
    generation_api_url: str = None,
    generation_api_key: str = None,
    model_id: str = "meta-llama/Llama-2-7b-chat-hf"
) -> str:
    """
    Generate an answer using the generation LLM and retrieved context.

    This function **always** generates an answer through the LLM, never returning
    raw chunk text directly.

    Args:
        question: The user's question
        context_chunks: Retrieved chunks from retrieve()
        generation_api_url: URL of generation LLM service
        generation_api_key: API key for generation service
        model_id: Model identifier (for reference/logging)

    Returns:
        str: Generated answer from the model (never raw chunks)
    """
    # Assemble context from chunks
    context_text = "\n\n".join([
        f"**{chunk['source_document']} — {chunk['section']}**:\n{chunk['text']}"
        for chunk in context_chunks
    ])

    if not context_chunks:
        # No relevant context; let the model respond honestly
        context_text = "[No relevant information found in knowledge base]"

    # Build system and user messages
    system_prompt = """You are a helpful operational assistant for Brasaland, a restaurant chain with locations in Colombia and Florida.
Answer questions using ONLY the provided context from our company knowledge base.
If the context doesn't contain the answer, say "I don't have that information in my knowledge base" and suggest a contact if applicable.
Answer in a friendly but professional tone, suitable for location managers, sales staff, and administrative teams.
Always cite which document or section your answer comes from.
Keep answers concise (1-2 paragraphs max) unless more detail is needed."""

    user_message = f"""Context from our knowledge base:

{context_text}

---

Question: {question}

Please answer the question using only the context above."""

    # Call generation API
    if not generation_api_url:
        raise ValueError("generation_api_url is required")

    headers = {}
    if generation_api_key:
        headers['Authorization'] = f'Bearer {generation_api_key}'

    payload = {
        "inputs": user_message,
        "parameters": {
            "max_new_tokens": 500,
            "temperature": 0.3,
            "do_sample": False
        }
    }

    # For Hugging Face Inference API or similar
    response = requests.post(generation_api_url, json=payload, headers=headers, timeout=60)
    response.raise_for_status()

    result = response.json()

    # Extract text from response (format varies by API)
    if isinstance(result, list) and len(result) > 0:
        # Hugging Face format: list with 'generated_text' key
        if isinstance(result[0], dict) and 'generated_text' in result[0]:
            return result[0]['generated_text']
        elif isinstance(result[0], str):
            return result[0]
    elif isinstance(result, dict):
        if 'generated_text' in result:
            return result['generated_text']
        elif 'result' in result:
            return result['result']

    raise ValueError(f"Unexpected generation response format: {result}")


def query(
    question: str,
    qdrant_client: QdrantClient,
    collection_name: str = "brasaland-knowledge",
    embedding_api_url: str = None,
    embedding_api_key: str = None,
    generation_api_url: str = None,
    generation_api_key: str = None,
    k: int = 5,
    min_score: float = 0.4,
    model_id: str = "meta-llama/Llama-2-7b-chat-hf"
) -> str:
    """
    End-to-end query: retrieve relevant chunks and generate an answer.

    This is the primary function external consumers should call. It orchestrates
    retrieve() and generate_answer() internally.

    Args:
        question: User's natural language question
        qdrant_client: Connected QdrantClient
        collection_name: Qdrant collection to search
        embedding_api_url: URL of embedding service
        embedding_api_key: API key for embedding service
        generation_api_url: URL of generation LLM service
        generation_api_key: API key for generation service
        k: Number of chunks to retrieve
        min_score: Minimum similarity threshold
        model_id: Generation model identifier

    Returns:
        str: Generated answer from the LLM (always; never raw chunks)
    """
    # Step 1: Retrieve relevant chunks
    context_chunks = retrieve(
        query_text=question,
        qdrant_client=qdrant_client,
        collection_name=collection_name,
        embedding_api_url=embedding_api_url,
        embedding_api_key=embedding_api_key,
        k=k,
        min_score=min_score
    )

    # Step 2: Generate answer from context
    answer = generate_answer(
        question=question,
        context_chunks=context_chunks,
        generation_api_url=generation_api_url,
        generation_api_key=generation_api_key,
        model_id=model_id
    )

    return answer


# Global Qdrant client (lazy-loaded on first use)
_qdrant_client: Optional[QdrantClient] = None


def get_qdrant_client() -> QdrantClient:
    """Get or create the global Qdrant client."""
    global _qdrant_client

    if _qdrant_client is None:
        qdrant_host = os.getenv("QDRANT_HOST", "localhost")
        qdrant_port = int(os.getenv("QDRANT_PORT", 6333))
        _qdrant_client = QdrantClient(host=qdrant_host, port=qdrant_port)

    return _qdrant_client
