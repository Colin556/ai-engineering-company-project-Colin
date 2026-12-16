"""
Unit tests for RAG pipeline: retrieve() and query().

Tests use mocked Qdrant client and generation LLM to avoid external dependencies.
"""

import pytest
from unittest.mock import Mock, MagicMock, patch
from qdrant_client.models import ScoredPoint, PointStruct


class TestRetrieve:
    """Tests for the retrieve() function."""

    def test_retrieve_returns_scored_points(self):
        """Test that retrieve() returns chunk payloads from Qdrant."""
        from rag_pipeline import retrieve

        # Mock Qdrant client
        mock_client = Mock()
        mock_scored_point_1 = ScoredPoint(
            id=1,
            version=1,
            score=0.85,
            payload={
                'text': 'Refund policy content',
                'source_document': 'brasaland-policies',
                'section': 'Refund Policies',
                'company': 'brasaland',
                'language': 'en',
                'chunk_index': 0
            }
        )
        mock_scored_point_2 = ScoredPoint(
            id=2,
            version=1,
            score=0.72,
            payload={
                'text': 'Refund process details',
                'source_document': 'brasaland-policies',
                'section': 'Refund Policies',
                'company': 'brasaland',
                'language': 'en',
                'chunk_index': 1
            }
        )
        mock_client.search.return_value = [mock_scored_point_1, mock_scored_point_2]

        # Mock embedding API - patch where it's imported in rag_setup
        with patch('rag_setup.embed_text_via_api') as mock_embed:
            mock_embed.return_value = [0.1, 0.2, 0.3]  # Mock embedding vector

            results = retrieve(
                query_text="What is your refund policy?",
                qdrant_client=mock_client,
                embedding_api_url="http://mock-embedding-api",
                k=5,
                min_score=0.4
            )

        # Verify results
        assert len(results) == 2
        assert results[0]['text'] == 'Refund policy content'
        assert results[0]['score'] == 0.85
        assert results[1]['text'] == 'Refund process details'
        assert results[1]['score'] == 0.72

    def test_retrieve_filters_by_min_score(self):
        """Test that retrieve() excludes results below min_score threshold."""
        from rag_pipeline import retrieve

        mock_client = Mock()
        # Qdrant already applies score_threshold, so search returns only high-scoring results
        mock_client.search.return_value = [
            ScoredPoint(
                id=1,
                version=1,
                score=0.85,
                payload={'text': 'Good result', 'source_document': 'doc1', 'section': 'sec1',
                        'company': 'brasaland', 'language': 'en', 'chunk_index': 0}
            )
        ]

        with patch('rag_setup.embed_text_via_api') as mock_embed:
            mock_embed.return_value = [0.1, 0.2]

            results = retrieve(
                query_text="test",
                qdrant_client=mock_client,
                embedding_api_url="http://mock",
                k=5,
                min_score=0.4
            )

        # Verify that search was called with score_threshold
        mock_client.search.assert_called_once()
        call_kwargs = mock_client.search.call_args[1]
        assert call_kwargs['score_threshold'] == 0.4

    def test_retrieve_returns_empty_on_no_results(self):
        """Test that retrieve() returns empty list when no results found."""
        from rag_pipeline import retrieve

        mock_client = Mock()
        mock_client.search.return_value = []

        with patch('rag_setup.embed_text_via_api') as mock_embed:
            mock_embed.return_value = [0.1, 0.2]

            results = retrieve(
                query_text="obscure question",
                qdrant_client=mock_client,
                embedding_api_url="http://mock",
                k=5,
                min_score=0.4
            )

        assert results == []


class TestGenerateAnswer:
    """Tests for the generate_answer() function."""

    def test_generate_answer_calls_lm(self):
        """Test that generate_answer() calls the generation LLM."""
        from rag_pipeline import generate_answer

        context_chunks = [
            {
                'text': 'Refunds are processed within 30 days.',
                'source_document': 'brasaland-policies',
                'section': 'Refund Policy'
            }
        ]

        with patch('rag_pipeline.requests.post') as mock_post:
            mock_response = Mock()
            mock_response.json.return_value = [
                {'generated_text': 'According to the policy, refunds are processed within 30 days.'}
            ]
            mock_post.return_value = mock_response

            answer = generate_answer(
                question="How long for refunds?",
                context_chunks=context_chunks,
                generation_api_url="http://mock-generation",
                generation_api_key="mock-key"
            )

        assert 'refunds' in answer.lower()
        mock_post.assert_called_once()

    def test_generate_answer_handles_no_context(self):
        """Test that generate_answer() responds honestly when no context found."""
        from rag_pipeline import generate_answer

        with patch('rag_pipeline.requests.post') as mock_post:
            mock_response = Mock()
            mock_response.json.return_value = [
                {'generated_text': "I don't have information about that in my knowledge base."}
            ]
            mock_post.return_value = mock_response

            answer = generate_answer(
                question="What is your secret recipe?",
                context_chunks=[],  # No context
                generation_api_url="http://mock-generation"
            )

        assert 'knowledge base' in answer.lower() or 'information' in answer.lower()

    def test_generate_answer_never_returns_raw_chunks(self):
        """Test that generate_answer() always goes through LLM, never returns raw chunk text."""
        from rag_pipeline import generate_answer

        raw_chunk_text = "This is the raw chunk text"
        context_chunks = [
            {
                'text': raw_chunk_text,
                'source_document': 'doc1',
                'section': 'section1'
            }
        ]

        with patch('rag_pipeline.requests.post') as mock_post:
            mock_response = Mock()
            # LLM transforms the chunk text into an answer
            mock_response.json.return_value = [
                {'generated_text': 'Generated answer based on the context.'}
            ]
            mock_post.return_value = mock_response

            answer = generate_answer(
                question="test?",
                context_chunks=context_chunks,
                generation_api_url="http://mock"
            )

        # Answer should be LLM-generated, not the raw chunk
        assert answer != raw_chunk_text
        assert 'Generated answer' in answer


class TestQuery:
    """Tests for the query() function."""

    def test_query_orchestrates_retrieve_and_generate(self):
        """Test that query() calls retrieve() and generate_answer() correctly."""
        from rag_pipeline import query

        mock_client = Mock()
        mock_client.search.return_value = [
            ScoredPoint(
                id=1,
                version=1,
                score=0.85,
                payload={
                    'text': 'Answer to the question',
                    'source_document': 'doc1',
                    'section': 'section1',
                    'company': 'brasaland',
                    'language': 'en',
                    'chunk_index': 0
                }
            )
        ]

        with patch('rag_setup.embed_text_via_api') as mock_embed, \
             patch('rag_pipeline.requests.post') as mock_post:
            mock_embed.return_value = [0.1, 0.2]
            mock_response = Mock()
            mock_response.json.return_value = [
                {'generated_text': 'Final generated answer.'}
            ]
            mock_post.return_value = mock_response

            answer = query(
                question="What is the refund policy?",
                qdrant_client=mock_client,
                embedding_api_url="http://mock-embedding",
                generation_api_url="http://mock-generation"
            )

        assert answer == 'Final generated answer.'

    def test_query_returns_string_answer(self):
        """Test that query() always returns a string (never raw chunks or objects)."""
        from rag_pipeline import query

        mock_client = Mock()
        mock_client.search.return_value = []

        with patch('rag_setup.embed_text_via_api') as mock_embed, \
             patch('rag_pipeline.requests.post') as mock_post:
            mock_embed.return_value = [0.1]
            mock_response = Mock()
            mock_response.json.return_value = [
                {'generated_text': 'String answer'}
            ]
            mock_post.return_value = mock_response

            result = query(
                question="test?",
                qdrant_client=mock_client,
                embedding_api_url="http://mock-emb",
                generation_api_url="http://mock-gen"
            )

        assert isinstance(result, str)
        assert result == 'String answer'


class TestDocumentChunker:
    """Tests for DocumentChunker class."""

    def test_chunker_splits_by_heading(self):
        """Test that DocumentChunker correctly identifies H2 headings as chunk boundaries."""
        from rag_setup import DocumentChunker

        content = """# Main Title
## Section One
This is content for section one with enough words to meet the token minimum.
It has multiple lines to ensure we have more than ten tokens here.
This should definitely meet the threshold.

## Section Two
More content here with enough words and additional details.
This section also has enough tokens to pass the minimum requirement.
We need to ensure adequate content in each section for the chunker to work correctly.
"""

        chunker = DocumentChunker()
        chunks = list(chunker.chunk_by_heading(content, 'test-doc'))

        assert len(chunks) >= 2
        assert any('Section One' in str(chunk['section']) for chunk in chunks)
        assert any('Section Two' in str(chunk['section']) for chunk in chunks)


    def test_chunker_ignores_empty_sections(self):
        """Test that DocumentChunker ignores sections with too little content."""
        from rag_setup import DocumentChunker

        content = """# Title
## Empty Section
(no real content)

## Proper Section
This is a section with enough words to be considered a valid chunk.
It contains substantial information that makes it useful.
"""

        chunker = DocumentChunker()
        chunks = list(chunker.chunk_by_heading(content, 'test-doc'))

        # Should only have the proper section (empty section should be filtered)
        assert len(chunks) == 1
        assert 'substantial' in chunks[0]['text'].lower()

    def test_deterministic_point_id_is_consistent(self):
        """Test that deterministic_point_id() generates the same ID for the same input."""
        from rag_setup import deterministic_point_id

        text = "Some chunk text"
        source_doc = "doc1"
        chunk_index = 0

        id1 = deterministic_point_id(text, source_doc, chunk_index)
        id2 = deterministic_point_id(text, source_doc, chunk_index)

        assert id1 == id2

    def test_deterministic_point_id_differs_for_different_input(self):
        """Test that deterministic_point_id() generates different IDs for different inputs."""
        from rag_setup import deterministic_point_id

        id1 = deterministic_point_id("Text A", "doc1", 0)
        id2 = deterministic_point_id("Text B", "doc1", 0)
        id3 = deterministic_point_id("Text A", "doc2", 0)

        assert id1 != id2
        assert id1 != id3
