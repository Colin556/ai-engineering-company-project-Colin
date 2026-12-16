"""
RAG Data Preparation: Document chunking and Qdrant indexing.

This module reads source documents from the knowledge base,
chunks them semantically, generates embeddings, and indexes
them into Qdrant.
"""

import os
import re
import hashlib
from pathlib import Path
from typing import Generator

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct


class DocumentChunker:
    """Splits markdown documents into semantic chunks."""

    def __init__(self, chunk_target_tokens: int = 400, overlap_sentences: int = 2):
        """
        Args:
            chunk_target_tokens: Target tokens per chunk (~300-500 words)
            overlap_sentences: Number of sentences to overlap between chunks
        """
        self.chunk_target_tokens = chunk_target_tokens
        self.overlap_sentences = overlap_sentences

    def tokenize(self, text: str) -> list[str]:
        """Rough tokenization: split on whitespace."""
        return text.split()

    def sentenceize(self, text: str) -> list[str]:
        """Split text into sentences using basic regex."""
        # Split on periods, question marks, exclamation points
        sentences = re.split(r'(?<=[.!?])\s+', text)
        return [s.strip() for s in sentences if s.strip()]

    def chunk_by_heading(self, content: str, source_doc: str) -> Generator[dict, None, None]:
        """
        Chunk markdown by H2/H3 headings, preserving section structure.

        Yields:
            dict with keys: text, source_document, section, chunk_index
        """
        lines = content.split('\n')
        chunks = []
        current_section = "Introduction"
        current_text = []
        chunk_index = 0

        for line in lines:
            # Detect H2 heading
            if line.startswith('## '):
                if current_text:
                    text = '\n'.join(current_text).strip()
                    if text and len(self.tokenize(text)) > 10:
                        chunks.append({
                            'text': text,
                            'source_document': source_doc,
                            'section': current_section,
                            'chunk_index': chunk_index
                        })
                        chunk_index += 1
                    current_text = []
                current_section = line[3:].strip()

            # Detect H3 heading (subsection)
            elif line.startswith('### ') and current_text:
                text = '\n'.join(current_text).strip()
                if text and len(self.tokenize(text)) > 10:
                    chunks.append({
                        'text': text,
                        'source_document': source_doc,
                        'section': current_section,
                        'chunk_index': chunk_index
                    })
                    chunk_index += 1
                current_text = []
                # Update section with H3 as subsection context
                current_section = line[4:].strip()

            else:
                # Skip title lines (H1) and empty lines
                if line.startswith('# ') or not line.strip():
                    continue
                current_text.append(line)

        # Finalize last chunk
        if current_text:
            text = '\n'.join(current_text).strip()
            if text and len(self.tokenize(text)) > 10:
                chunks.append({
                    'text': text,
                    'source_document': source_doc,
                    'section': current_section,
                    'chunk_index': chunk_index
                })

        for chunk in chunks:
            yield chunk

    def chunk_document(self, file_path: str, source_doc: str) -> Generator[dict, None, None]:
        """
        Read and chunk a markdown document.

        Args:
            file_path: Path to markdown file
            source_doc: Identifier (e.g., 'brasaland-policies')

        Yields:
            Chunk dictionaries with text, source_document, section, chunk_index
        """
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()

        yield from self.chunk_by_heading(content, source_doc)


def embed_text_via_api(text: str, api_url: str, api_key: str = None) -> list[float]:
    """
    Generate embeddings via an external API (e.g., Hugging Face Inference API).

    Args:
        text: Text to embed
        api_url: API endpoint URL
        api_key: Optional API key (may be passed as header or query param)

    Returns:
        list[float]: Embedding vector
    """
    import requests

    headers = {}
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'

    payload = {'inputs': text}
    response = requests.post(api_url, json=payload, headers=headers, timeout=30)
    response.raise_for_status()

    # Expect response like [[0.1, 0.2, ...]] or {"embedding": [...]}
    result = response.json()
    if isinstance(result, list) and len(result) > 0:
        # Hugging Face format: list of lists
        return result[0]
    elif isinstance(result, dict) and 'embedding' in result:
        return result['embedding']
    else:
        raise ValueError(f"Unexpected embedding response format: {result}")


def deterministic_point_id(text: str, source_doc: str, chunk_index: int) -> int:
    """
    Generate a deterministic point ID using SHA256 hash.

    This ensures the same chunk always gets the same ID, preventing duplicates
    if setup() is re-run.

    Args:
        text: Chunk text
        source_doc: Source document identifier
        chunk_index: Chunk index within the document

    Returns:
        int: Deterministic ID (truncated to fit Qdrant's requirements)
    """
    key = f"{source_doc}:{chunk_index}:{text[:100]}"
    hash_obj = hashlib.sha256(key.encode())
    # Use first 8 bytes of hash as a 64-bit integer
    return int(hash_obj.hexdigest()[:16], 16)


def setup_qdrant(
    knowledge_base_path: str,
    qdrant_host: str = "localhost",
    qdrant_port: int = 6333,
    collection_name: str = "brasaland-knowledge",
    embedding_api_url: str = None,
    embedding_api_key: str = None,
    embedding_dim: int = 384,
    clear_existing: bool = True
) -> QdrantClient:
    """
    Set up Qdrant collection and index all documents from the knowledge base.

    This function is **idempotent**: re-running it with the same documents
    will not create duplicates because point IDs are deterministic.

    Args:
        knowledge_base_path: Directory containing markdown files (e.g., docs/company-knowledge-base/)
        qdrant_host: Qdrant server host
        qdrant_port: Qdrant server port
        collection_name: Name of the collection to create/use
        embedding_api_url: URL of embedding service (required unless using local model)
        embedding_api_key: API key for embedding service (optional)
        embedding_dim: Embedding vector dimension (must match embeddings model)
        clear_existing: If True, delete and recreate the collection

    Returns:
        QdrantClient: Connected Qdrant client
    """
    client = QdrantClient(host=qdrant_host, port=qdrant_port)

    # Check if collection exists and optionally clear it
    collections = client.get_collections()
    collection_exists = any(c.name == collection_name for c in collections.collections)

    if collection_exists and clear_existing:
        print(f"Deleting existing collection '{collection_name}'...")
        client.delete_collection(collection_name)
        collection_exists = False

    # Create collection if it doesn't exist
    if not collection_exists:
        print(f"Creating collection '{collection_name}' with {embedding_dim}-dim vectors...")
        client.create_collection(
            collection_name=collection_name,
            vectors_config=VectorParams(size=embedding_dim, distance=Distance.COSINE),
        )

    # Index all markdown files from knowledge base
    knowledge_base = Path(knowledge_base_path)
    if not knowledge_base.exists():
        raise FileNotFoundError(f"Knowledge base path not found: {knowledge_base_path}")

    chunker = DocumentChunker()
    points_to_upsert = []
    total_chunks = 0

    for markdown_file in sorted(knowledge_base.glob("*.md")):
        source_doc = markdown_file.stem  # e.g., 'brasaland-policies'
        print(f"Processing {markdown_file.name}...")

        for chunk in chunker.chunk_document(str(markdown_file), source_doc):
            # Generate embedding
            if embedding_api_url:
                vector = embed_text_via_api(chunk['text'], embedding_api_url, embedding_api_key)
            else:
                raise ValueError("embedding_api_url is required; configure embeddings service in .env")

            # Create point with deterministic ID
            point_id = deterministic_point_id(chunk['text'], source_doc, chunk['chunk_index'])
            payload = {
                'text': chunk['text'],
                'source_document': source_doc,
                'section': chunk['section'],
                'company': 'brasaland',
                'language': 'en',
                'chunk_index': chunk['chunk_index'],
            }

            point = PointStruct(id=point_id, vector=vector, payload=payload)
            points_to_upsert.append(point)
            total_chunks += 1

            # Batch upsert every 50 chunks to avoid memory issues
            if len(points_to_upsert) >= 50:
                client.upsert(collection_name=collection_name, points=points_to_upsert)
                print(f"  Upserted {len(points_to_upsert)} chunks...")
                points_to_upsert = []

    # Final upsert for remaining chunks
    if points_to_upsert:
        client.upsert(collection_name=collection_name, points=points_to_upsert)
        print(f"  Upserted {len(points_to_upsert)} chunks...")

    print(f"✓ Setup complete: {total_chunks} chunks indexed into '{collection_name}'")
    return client


if __name__ == "__main__":
    # For manual testing/setup
    import sys
    
    # Read from environment or use defaults
    kb_path = os.getenv(
        "KNOWLEDGE_BASE_PATH",
        "docs/company-knowledge-base"
    )
    embedding_url = os.getenv("EMBEDDING_API_URL")
    embedding_key = os.getenv("EMBEDDING_API_KEY")
    qdrant_host = os.getenv("QDRANT_HOST", "localhost")
    qdrant_port = int(os.getenv("QDRANT_PORT", 6333))

    if not embedding_url:
        print("Error: EMBEDDING_API_URL not set in environment")
        sys.exit(1)

    setup_qdrant(
        knowledge_base_path=kb_path,
        qdrant_host=qdrant_host,
        qdrant_port=qdrant_port,
        embedding_api_url=embedding_url,
        embedding_api_key=embedding_key,
    )
