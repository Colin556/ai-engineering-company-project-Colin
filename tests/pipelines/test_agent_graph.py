"""
Evaluation tests for LangGraph RAG agent.

These evals test:
1. Routing correctness: verify nodes execute in expected order
2. Answer grounding: verify answers are based on company knowledge base
3. Edge case handling: empty questions, no context scenarios

Evals use mocked Qdrant and generation APIs to avoid external dependencies
while still validating the agent graph structure and decision flow.

Run with:
    pytest tests/pipelines/test_agent_graph.py -v
"""

import pytest
from unittest.mock import Mock, patch, MagicMock
from qdrant_client.models import ScoredPoint
import sys
from pathlib import Path

# Add services/api to path for imports
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "api"))


# ============================================================================
# Eval 1: Routing Correctness - Empty Question
# ============================================================================

class TestAgentRoutingEmptyQuestion:
    """
    Eval: validate_question node must reject empty questions and route to END.
    
    Expected behavior:
    - Nodes executed: ["validate_question"]
    - Answer contains "empty" error
    - No retrieve or generate nodes run
    """

    def test_empty_question_routes_to_end(self):
        """Empty question should be rejected at validate_question node."""
        from agent_graph import run_rag_agent
        
        result = run_rag_agent(
            question="",  # Empty question
            collection_name="brasaland-knowledge",
            embedding_api_url="http://mock-embedding",
            generation_api_url="http://mock-generation"
        )
        
        # Only validation node should run
        assert result["nodes_executed"] == ["validate_question"]
        
        # Answer should indicate error
        assert "empty" in result["answer"].lower()
        
        # No context should be retrieved
        assert len(result["context_chunks"]) == 0
        
        # Trace should show rejection
        assert len(result["trace"]) == 1
        assert result["trace"][0]["node"] == "validate_question"
        assert result["trace"][0].get("decision") == "REJECT_EMPTY"

    def test_whitespace_only_question_routes_to_end(self):
        """Whitespace-only question should be rejected like empty."""
        from agent_graph import run_rag_agent
        
        result = run_rag_agent(
            question="   \t\n  ",  # Whitespace only
            collection_name="brasaland-knowledge",
            embedding_api_url="http://mock-embedding",
            generation_api_url="http://mock-generation"
        )
        
        assert result["nodes_executed"] == ["validate_question"]
        assert "empty" in result["answer"].lower()


# ============================================================================
# Eval 2: Routing Correctness - Full Flow with Context
# ============================================================================

class TestAgentRoutingWithContext:
    """
    Eval: Valid question with context should execute: validate → retrieve → generate.
    
    Expected behavior:
    - Nodes executed: ["validate_question", "retrieve_context", "generate_answer"]
    - Context chunks are retrieved
    - Answer is generated from context
    - Trace shows all three nodes
    """

    def test_valid_question_runs_full_flow(self):
        """Valid question with context should run all three nodes in order."""
        from agent_graph import run_rag_agent
        
        # Mock Qdrant retrieval
        with patch('agent_graph.retrieve') as mock_retrieve:
            mock_chunks = [
                {
                    'text': 'Brasaland has 14 locations in Colombia and Florida.',
                    'source_document': 'company-overview',
                    'section': 'Locations',
                    'score': 0.85
                },
                {
                    'text': 'The chain specializes in grilled foods.',
                    'source_document': 'company-overview',
                    'section': 'Products',
                    'score': 0.78
                }
            ]
            mock_retrieve.return_value = mock_chunks
            
            # Mock generation
            with patch('agent_graph.generate_answer') as mock_generate:
                mock_generate.return_value = (
                    "Brasaland is a restaurant chain with 14 locations in Colombia and Florida, "
                    "specializing in grilled foods."
                )
                
                result = run_rag_agent(
                    question="Tell me about Brasaland",
                    collection_name="brasaland-knowledge",
                    embedding_api_url="http://mock-embedding",
                    generation_api_url="http://mock-generation"
                )
        
        # Verify full flow executed
        assert result["nodes_executed"] == [
            "validate_question",
            "retrieve_context",
            "generate_answer"
        ]
        
        # Verify context was retrieved
        assert len(result["context_chunks"]) == 2
        assert result["context_chunks"][0]["text"] == mock_chunks[0]["text"]
        
        # Verify answer was generated
        assert "Brasaland" in result["answer"]
        
        # Verify trace shows all nodes
        assert len(result["trace"]) == 3
        node_names = [entry["node"] for entry in result["trace"]]
        assert node_names == [
            "validate_question",
            "retrieve_context",
            "generate_answer"
        ]


# ============================================================================
# Eval 3: Routing Correctness - No Context Scenario
# ============================================================================

class TestAgentRoutingNoContext:
    """
    Eval: When retrieve returns empty context, route to handle_no_context node.
    
    Expected behavior:
    - Nodes executed: ["validate_question", "retrieve_context", "handle_no_context"]
    - Answer acknowledges lack of knowledge
    - No generate_answer node runs
    - Trace shows routing decision
    """

    def test_no_context_routes_to_no_context_handler(self):
        """Empty retrieval results should route to handle_no_context node."""
        from agent_graph import run_rag_agent
        
        # Mock empty retrieval
        with patch('agent_graph.retrieve') as mock_retrieve:
            mock_retrieve.return_value = []  # No chunks found
            
            result = run_rag_agent(
                question="What is a very obscure question about Brasaland?",
                collection_name="brasaland-knowledge",
                embedding_api_url="http://mock-embedding",
                generation_api_url="http://mock-generation"
            )
        
        # Verify routing to no_context handler
        assert "retrieve_context" in result["nodes_executed"]
        assert "handle_no_context" in result["nodes_executed"]
        assert "generate_answer" not in result["nodes_executed"]
        
        # Verify full flow
        assert result["nodes_executed"] == [
            "validate_question",
            "retrieve_context",
            "handle_no_context"
        ]
        
        # Answer should acknowledge lack of knowledge
        assert "don't have" in result["answer"].lower() or "no" in result["answer"].lower()
        
        # Verify trace
        assert len(result["trace"]) == 3
        assert result["trace"][1]["node"] == "retrieve_context"
        assert result["trace"][2]["node"] == "handle_no_context"


# ============================================================================
# Eval 4: Answer Grounding in Knowledge Base
# ============================================================================

class TestAnswerGrounding:
    """
    Eval: Answers must be grounded in company knowledge base facts.
    
    This eval uses known facts from Brasaland company data:
    - Brasaland has 14 locations in Colombia and Florida
    - It specializes in grilled foods (meats, vegetables)
    - Has inventory system for ingredients
    
    For this question, the generated answer must reference these known facts.
    """

    def test_answer_cites_company_facts(self):
        """Answer about Brasaland should cite known company facts."""
        from agent_graph import run_rag_agent
        
        # Mock retrieval with real Brasaland facts
        with patch('agent_graph.retrieve') as mock_retrieve:
            # This simulates what retrieve() would return from real knowledge base
            mock_chunks = [
                {
                    'text': (
                        'Brasaland is a grilled-food restaurant chain with 14 locations '
                        'across Colombia and Florida. Each location maintains an inventory '
                        'system for ingredients including meats, vegetables, sauces, beverages, '
                        'and packaging.'
                    ),
                    'source_document': 'Brasaland_BRIEFING.md',
                    'section': '1. Your Company',
                    'score': 0.92
                }
            ]
            mock_retrieve.return_value = mock_chunks
            
            # Mock generation that uses the context
            with patch('agent_graph.generate_answer') as mock_generate:
                expected_answer = (
                    "Brasaland is a grilled-food restaurant chain with 14 locations "
                    "across Colombia and Florida. The company operates an inventory system "
                    "to manage ingredients including meats, vegetables, sauces, and beverages."
                )
                mock_generate.return_value = expected_answer
                
                result = run_rag_agent(
                    question="What is Brasaland and how many locations does it have?",
                    collection_name="brasaland-knowledge",
                    embedding_api_url="http://mock-embedding",
                    generation_api_url="http://mock-generation"
                )
        
        # Verify answer contains grounding facts
        answer = result["answer"].lower()
        assert "brasaland" in answer
        assert "14" in answer or "fourteen" in answer
        assert "colombia" in answer or "florida" in answer or "locations" in answer
        
        # Verify context was retrieved (source of grounding)
        assert len(result["context_chunks"]) > 0
        assert "14 locations" in result["context_chunks"][0]["text"]


# ============================================================================
# Eval 5: Trace Contains All Necessary Information
# ============================================================================

class TestTraceCompleteness:
    """
    Eval: Every run must produce a queryable trace with node execution details.
    
    Trace must include:
    - Node name
    - Timestamp
    - Input summary
    - Output summary
    - Routing decision (if applicable)
    """

    def test_trace_includes_all_fields(self):
        """Trace entries must have complete information for analysis."""
        from agent_graph import run_rag_agent
        
        with patch('agent_graph.retrieve') as mock_retrieve:
            mock_retrieve.return_value = []  # Trigger no_context path
            
            result = run_rag_agent(
                question="Test question",
                collection_name="brasaland-knowledge",
                embedding_api_url="http://mock-embedding",
                generation_api_url="http://mock-generation"
            )
        
        trace = result["trace"]
        
        # Every trace entry must have required fields
        for entry in trace:
            assert "node" in entry
            assert "timestamp" in entry
            assert "input_summary" in entry
            assert "output_summary" in entry
            
            # Timestamps must be ISO 8601 format
            assert "T" in entry["timestamp"]  # ISO format includes T
            
            # Summaries must be dicts (not full data, just summaries)
            assert isinstance(entry["input_summary"], dict)
            assert isinstance(entry["output_summary"], dict)
        
        # First node should be validate_question
        assert trace[0]["node"] == "validate_question"
        
        # Validate node should have input_summary with question_len
        assert "question_len" in trace[0]["input_summary"]


# ============================================================================
# Eval 6: Configuration Validation
# ============================================================================

class TestConfigurationValidation:
    """
    Eval: Agent must validate required configuration upfront.
    
    Missing embedding_api_url or generation_api_url should raise ValueError
    before any node execution.
    """

    def test_missing_embedding_url_raises_error(self):
        """Missing embedding API URL should raise ValueError."""
        from agent_graph import run_rag_agent
        
        with pytest.raises(ValueError, match="embedding_api_url"):
            run_rag_agent(
                question="Test question",
                collection_name="brasaland-knowledge",
                embedding_api_url=None,  # Missing
                generation_api_url="http://mock-generation"
            )

    def test_missing_generation_url_raises_error(self):
        """Missing generation API URL should raise ValueError."""
        from agent_graph import run_rag_agent
        
        with pytest.raises(ValueError, match="generation_api_url"):
            run_rag_agent(
                question="Test question",
                collection_name="brasaland-knowledge",
                embedding_api_url="http://mock-embedding",
                generation_api_url=None  # Missing
            )


# ============================================================================
# Eval 7: Graph Compilation
# ============================================================================

class TestGraphCompilation:
    """
    Eval: Graph must compile successfully before execution.
    
    Compilation should catch structural errors (unconnected nodes, mistyped state, etc.)
    at initialization time, not during execution.
    """

    def test_graph_compiles_successfully(self):
        """Graph must compile without structural errors."""
        from agent_graph import get_compiled_graph
        
        graph = get_compiled_graph()
        
        # Graph must be callable (invokable)
        assert graph is not None
        assert callable(graph.invoke)
        
        # Graph should have expected nodes
        assert hasattr(graph, 'nodes')

    def test_compiled_graph_singleton(self):
        """get_compiled_graph() should return singleton."""
        from agent_graph import get_compiled_graph
        
        graph1 = get_compiled_graph()
        graph2 = get_compiled_graph()
        
        # Should be the same object (singleton pattern)
        assert graph1 is graph2


# ============================================================================
# Eval 8: Integration - End-to-end with Mocked APIs
# ============================================================================

class TestEndToEndIntegration:
    """
    Eval: Full integration test with mocked external dependencies.
    
    This tests the complete flow: question input → validation → retrieval → generation → answer output.
    """

    def test_end_to_end_with_mocked_apis(self):
        """Full flow should work with all APIs mocked."""
        from agent_graph import run_rag_agent
        
        with patch('agent_graph.retrieve') as mock_retrieve:
            with patch('agent_graph.generate_answer') as mock_generate:
                # Setup mocks
                mock_retrieve.return_value = [
                    {
                        'text': 'Brasaland inventory system fact',
                        'source_document': 'docs',
                        'section': 'Inventory',
                        'score': 0.88
                    }
                ]
                mock_generate.return_value = "Answer based on retrieved fact"
                
                # Run agent
                result = run_rag_agent(
                    question="How does Brasaland manage inventory?",
                    collection_name="brasaland-knowledge",
                    embedding_api_url="http://mock-embedding",
                    generation_api_url="http://mock-generation"
                )
                
                # Verify complete output
                assert result["answer"] == "Answer based on retrieved fact"
                assert len(result["nodes_executed"]) == 3
                assert len(result["trace"]) == 3
                assert len(result["context_chunks"]) == 1
                
                # Verify mocks were called
                mock_retrieve.assert_called_once()
                mock_generate.assert_called_once()


# ============================================================================
# Eval 9: Retrieval Node Separation
# ============================================================================

class TestRetrievalNodeSeparation:
    """
    Eval: Retrieve and generate MUST be separate nodes, not monolithic query().
    
    This validates that we don't use the old query() function that bundles
    both retrieve and generate together, which would collapse the explicit flow.
    """

    def test_retrieve_node_calls_retrieve_function(self):
        """retrieve_context node must call retrieve(), not query()."""
        from agent_graph import run_rag_agent
        
        with patch('agent_graph.retrieve') as mock_retrieve:
            # Setup
            mock_retrieve.return_value = [
                {'text': 'fact', 'source_document': 'doc', 'section': 'sec', 'score': 0.85}
            ]
            
            with patch('agent_graph.generate_answer') as mock_generate:
                mock_generate.return_value = "answer"
                
                result = run_rag_agent(
                    question="Test",
                    collection_name="brasaland-knowledge",
                    embedding_api_url="http://mock",
                    generation_api_url="http://mock"
                )
        
        # Verify retrieve was called (should be)
        mock_retrieve.assert_called()
        
        # Verify generate_answer was called (not the old monolithic query)
        mock_generate.assert_called()
        
        # Verify nodes executed in correct order (retrieve before generate)
        assert result["nodes_executed"] == [
            "validate_question",
            "retrieve_context",
            "generate_answer"
        ]



if __name__ == "__main__":
    pytest.main([__file__, "-v"])
