"""
LangGraph-based RAG agent: Explicit, traceable question-answering flow.

This module migrates the RAG system from a black-box query() function
to an explicit state machine with separate retrieve and generate nodes.

Responsibilities:
- Define AgentState with minimal, explicit fields (no non-serializable objects)
- Implement nodes: validate_question, retrieve_context, generate_answer, handle_no_context
- Define conditional edges based on explicit output conditions
- Compile the graph with structural validation
- Provide checkpointing and structured tracing for every run
"""

import json
import logging
import os
from typing import Optional, TypedDict
from datetime import datetime

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver

from qdrant_client import QdrantClient
from rag_pipeline import retrieve, generate_answer, get_qdrant_client

logger = logging.getLogger(__name__)


# ============================================================================
# State Definition
# ============================================================================

class AgentState(TypedDict, total=False):
    """
    Minimal state passed between nodes.
    
    Fields are explicitly listed to enforce a clear contract and enable
    static analysis. Only necessary fields are included; full conversation
    history is not included without explicit justification.
    
    IMPORTANT: State must be serializable (JSON/msgpack compatible) for checkpointing.
    Non-serializable objects (clients, functions) are passed through context, not state.
    """
    # Input from user
    question: str
    
    # Configuration (strings and simple types only - no client objects)
    collection_name: str
    embedding_api_url: str
    embedding_api_key: Optional[str]
    generation_api_url: str
    generation_api_key: Optional[str]
    model_id: str
    
    # Retrieved context (populated by retrieve node)
    context_chunks: list[dict]  # Chunks from Qdrant with text, source_document, section, score
    
    # Final answer (populated by generate node)
    answer: str
    
    # Trace of execution (for debugging and evaluation)
    trace: list[dict]  # Each dict: {node: str, timestamp: str, input_summary: dict, output_summary: dict}
    
    # Node routing decision
    nodes_executed: list[str]  # Track which nodes have run, for validation


# ============================================================================
# Node Implementations
# ============================================================================

def validate_question(state: AgentState) -> AgentState:
    """
    Validate the input question. Route to error/END if question is empty.
    
    This node is the entry point and runs first.
    """
    node_name = "validate_question"
    trace_entry = {
        "node": node_name,
        "timestamp": datetime.now().isoformat(),
        "input_summary": {"question_len": len(state.get("question", ""))},
    }
    
    question = state.get("question", "").strip()
    
    # Validation logic
    if not question:
        trace_entry["decision"] = "REJECT_EMPTY"
        trace_entry["output_summary"] = {"reason": "Question is empty or whitespace"}
        logger.info(f"{node_name}: Empty question rejected")
        
        state["answer"] = "Error: Question cannot be empty."
        state["nodes_executed"] = state.get("nodes_executed", []) + [node_name]
        state["trace"] = state.get("trace", []) + [trace_entry]
        return state
    
    # Question is valid; mark for next node
    trace_entry["decision"] = "ACCEPT"
    trace_entry["output_summary"] = {"question_len": len(question)}
    
    state["question"] = question
    state["nodes_executed"] = state.get("nodes_executed", []) + [node_name]
    state["trace"] = state.get("trace", []) + [trace_entry]
    
    logger.info(f"{node_name}: Question accepted ({len(question)} chars)")
    return state


def retrieve_context_node(state: AgentState) -> AgentState:
    """
    Retrieve relevant context chunks from Qdrant using the validated question.
    
    This node reuses the retrieve() function from rag_pipeline.py and stores
    results in state["context_chunks"] for the next node.
    """
    node_name = "retrieve_context"
    trace_entry = {
        "node": node_name,
        "timestamp": datetime.now().isoformat(),
        "input_summary": {"question_len": len(state["question"])},
    }
    
    try:
        # Get Qdrant client (created fresh since it's not in state)
        qdrant_client = get_qdrant_client()
        
        # Retrieve context using existing pipeline function
        context_chunks = retrieve(
            query_text=state["question"],
            qdrant_client=qdrant_client,
            collection_name=state["collection_name"],
            embedding_api_url=state["embedding_api_url"],
            embedding_api_key=state.get("embedding_api_key"),
            k=5,
            min_score=0.4
        )
        
        trace_entry["output_summary"] = {
            "chunks_retrieved": len(context_chunks),
            "avg_score": sum(c.get("score", 0) for c in context_chunks) / len(context_chunks) if context_chunks else 0
        }
        
        state["context_chunks"] = context_chunks
        state["nodes_executed"] = state.get("nodes_executed", []) + [node_name]
        state["trace"] = state.get("trace", []) + [trace_entry]
        
        logger.info(f"{node_name}: Retrieved {len(context_chunks)} chunks")
        return state
        
    except Exception as e:
        logger.error(f"{node_name}: Retrieval failed: {e}")
        trace_entry["error"] = str(e)
        trace_entry["output_summary"] = {"chunks_retrieved": 0}
        
        state["context_chunks"] = []
        state["nodes_executed"] = state.get("nodes_executed", []) + [node_name]
        state["trace"] = state.get("trace", []) + [trace_entry]
        
        return state


def generate_answer_node(state: AgentState) -> AgentState:
    """
    Generate an answer from the retrieved context using the generation LLM.
    
    This node reuses the generate_answer() function from rag_pipeline.py with
    context already retrieved by retrieve_context_node. It does NOT call
    the monolithic query() function, ensuring the flow remains explicit.
    """
    node_name = "generate_answer"
    trace_entry = {
        "node": node_name,
        "timestamp": datetime.now().isoformat(),
        "input_summary": {
            "question_len": len(state["question"]),
            "context_chunks": len(state.get("context_chunks", []))
        },
    }
    
    try:
        answer = generate_answer(
            question=state["question"],
            context_chunks=state["context_chunks"],
            generation_api_url=state["generation_api_url"],
            generation_api_key=state.get("generation_api_key"),
            model_id=state["model_id"]
        )
        
        trace_entry["output_summary"] = {"answer_len": len(answer)}
        
        state["answer"] = answer
        state["nodes_executed"] = state.get("nodes_executed", []) + [node_name]
        state["trace"] = state.get("trace", []) + [trace_entry]
        
        logger.info(f"{node_name}: Answer generated ({len(answer)} chars)")
        return state
        
    except Exception as e:
        logger.error(f"{node_name}: Generation failed: {e}")
        trace_entry["error"] = str(e)
        trace_entry["output_summary"] = {"answer_len": 0}
        
        state["answer"] = f"Error: Failed to generate answer: {str(e)}"
        state["nodes_executed"] = state.get("nodes_executed", []) + [node_name]
        state["trace"] = state.get("trace", []) + [trace_entry]
        
        return state


def handle_no_context_node(state: AgentState) -> AgentState:
    """
    Handle the case where retrieval found no relevant context.
    
    This node is routed to by a conditional edge when context_chunks is empty.
    It generates an honest answer acknowledging lack of knowledge.
    """
    node_name = "handle_no_context"
    trace_entry = {
        "node": node_name,
        "timestamp": datetime.now().isoformat(),
        "input_summary": {
            "question_len": len(state["question"]),
            "context_chunks": 0
        },
    }
    
    answer = (
        "I searched the knowledge base but didn't find relevant information "
        "about your question. Please contact your manager or the operations team "
        "for assistance."
    )
    
    trace_entry["output_summary"] = {"answer_len": len(answer), "reason": "no_context"}
    
    state["answer"] = answer
    state["nodes_executed"] = state.get("nodes_executed", []) + [node_name]
    state["trace"] = state.get("trace", []) + [trace_entry]
    
    logger.info(f"{node_name}: No-context response generated")
    return state


# ============================================================================
# Conditional Routing Logic
# ============================================================================

def should_retrieve(state: AgentState) -> str:
    """
    Decide whether to route to retrieve node after validation.
    
    Returns:
        "retrieve" if question is valid, "end" if validation failed
    """
    # If answer is already set (error from validate_question), skip to end
    if state.get("answer"):
        return "end"
    
    return "retrieve"


def should_generate(state: AgentState) -> str:
    """
    Decide whether to route to generate or handle_no_context after retrieval.
    
    Returns:
        "generate" if context was retrieved, "no_context" if empty
    """
    context_chunks = state.get("context_chunks", [])
    
    if not context_chunks:
        return "no_context"
    
    return "generate"


# ============================================================================
# Graph Construction and Compilation
# ============================================================================

def build_rag_agent_graph():
    """
    Build and compile the RAG agent graph.
    
    The graph structure:
        validate_question
            ↓ (conditional)
            ├→ retrieve_context
            │   ↓ (conditional)
            │   ├→ generate_answer → END
            │   └→ handle_no_context → END
            └→ END (if validation failed)
    
    Returns:
        CompiledStateGraph: Compiled graph ready for invocation
        
    Raises:
        ValueError: If graph compilation fails (structural errors)
    """
    workflow = StateGraph(AgentState)
    
    # Add nodes
    workflow.add_node("validate_question", validate_question)
    workflow.add_node("retrieve_context", retrieve_context_node)
    workflow.add_node("generate_answer", generate_answer_node)
    workflow.add_node("handle_no_context", handle_no_context_node)
    
    # Set entry point
    workflow.set_entry_point("validate_question")
    
    # Add edges with conditions
    workflow.add_conditional_edges(
        "validate_question",
        should_retrieve,
        {
            "retrieve": "retrieve_context",
            "end": END
        }
    )
    
    workflow.add_conditional_edges(
        "retrieve_context",
        should_generate,
        {
            "generate": "generate_answer",
            "no_context": "handle_no_context"
        }
    )
    
    # Terminal edges
    workflow.add_edge("generate_answer", END)
    workflow.add_edge("handle_no_context", END)
    
    # Compile with memory checkpointing
    checkpointer = MemorySaver()
    compiled_graph = workflow.compile(checkpointer=checkpointer)
    
    logger.info("RAG agent graph compiled successfully")
    return compiled_graph


# ============================================================================
# Singleton Graph Instance
# ============================================================================

_compiled_graph = None


def get_compiled_graph():
    """
    Get or create the singleton compiled graph.
    
    Compilation happens once at startup or first use, so structural errors
    are caught early.
    """
    global _compiled_graph
    
    if _compiled_graph is None:
        try:
            _compiled_graph = build_rag_agent_graph()
        except Exception as e:
            logger.error(f"Failed to compile RAG agent graph: {e}")
            raise
    
    return _compiled_graph


# ============================================================================
# Graph Invocation
# ============================================================================

def run_rag_agent(
    question: str,
    collection_name: str = "brasaland-knowledge",
    embedding_api_url: str = None,
    embedding_api_key: str = None,
    generation_api_url: str = None,
    generation_api_key: str = None,
    model_id: str = "meta-llama/Llama-2-7b-chat-hf"
) -> dict:
    """
    Execute the RAG agent graph end-to-end.
    
    This function initializes state, invokes the compiled graph, and returns
    the final state including answer and trace.
    
    Args:
        question: User's natural language question
        collection_name: Qdrant collection to search
        embedding_api_url: URL of embedding service
        embedding_api_key: Optional API key for embedding service
        generation_api_url: URL of generation LLM service
        generation_api_key: Optional API key for generation service
        model_id: Generation model identifier
    
    Returns:
        dict: Final state including 'answer', 'context_chunks', 'trace', 'nodes_executed'
    
    Raises:
        ValueError: If required configuration is missing
    """
    # Validate required configuration
    if not embedding_api_url:
        raise ValueError("embedding_api_url is required")
    if not generation_api_url:
        raise ValueError("generation_api_url is required")
    
    # Initialize state (no client objects - they're created fresh in nodes)
    initial_state: AgentState = {
        "question": question,
        "collection_name": collection_name,
        "embedding_api_url": embedding_api_url,
        "embedding_api_key": embedding_api_key,
        "generation_api_url": generation_api_url,
        "generation_api_key": generation_api_key,
        "model_id": model_id,
        "context_chunks": [],
        "answer": "",
        "trace": [],
        "nodes_executed": [],
    }
    
    # Get compiled graph
    graph = get_compiled_graph()
    
    # Invoke graph with thread-based checkpointing
    # Thread ID allows later inspection or resumption of this run
    thread_id = f"run_{datetime.now().timestamp()}"
    
    final_state = graph.invoke(
        initial_state,
        config={"configurable": {"thread_id": thread_id}}
    )
    
    logger.info(f"Agent graph execution completed. Nodes run: {final_state['nodes_executed']}")
    
    return final_state
