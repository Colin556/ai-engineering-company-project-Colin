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
import re
from typing import Optional, TypedDict
from datetime import datetime, timezone

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver

from qdrant_client import QdrantClient
from rag_pipeline import retrieve, generate_answer, get_qdrant_client
import agent_memory
from agent_tools import (
    lookup_incident, search_incidents, IncidentInfo,
    lookup_inventory_product, search_inventory_products, InventoryInfo
)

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
    
    # Tool results (populated by tool nodes)
    incident_lookup_result: Optional[str]  # JSON string of IncidentInfo or error message
    inventory_lookup_result: Optional[str]  # JSON string of InventoryInfo or error message
    
    # Tool service URLs and tokens (for routing decisions)
    incident_service_url: Optional[str]
    incident_service_token: Optional[str]
    inventory_service_url: Optional[str]
    inventory_service_token: Optional[str]
    
    # Final answer (populated by generate node)
    answer: str
    
    # Trace of execution (for debugging and evaluation)
    trace: list[dict]  # Each dict: {node: str, timestamp: str, input_summary: dict, output_summary: dict}
    
    # Node routing decision
    nodes_executed: list[str]  # Track which nodes have run, for validation
    tools_used: list[str]  # Track which tools were invoked ("rag", "incident", "inventory")

    # Long-term memory (only active when user_id is provided)
    user_id: Optional[str]
    session_id: Optional[str]
    memory_notes: list[dict]  # Recalled approved memories (unverified user notes)
    memory_ack: Optional[str]  # Outcome of a pending proposal resolved this turn
    memory_proposal_raw: Optional[dict]  # Model's self-evaluation output (not yet screened)
    memory_status: Optional[dict]  # Summary of memory activity this turn, for the API response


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
    
    When tool results are present (incident or inventory lookup), incorporates
    them into the context before generation. This ensures tool results are
    prioritized and included in the answer.
    
    This node reuses the generate_answer() function from rag_pipeline.py with
    context already retrieved by retrieve_context_node. It does NOT call
    the monolithic query() function, ensuring the flow remains explicit.
    """
    node_name = "generate_answer"
    trace_entry = {
        "node": node_name,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "input_summary": {
            "question_len": len(state["question"]),
            "context_chunks": len(state.get("context_chunks", [])),
            "tool_results": len([t for t in state.get("tools_used", []) if t])
        },
    }
    
    try:
        # Prepare context from both RAG and tools
        context_chunks = state.get("context_chunks", [])
        tool_context = []
        
        # Include tool results if available
        if state.get("incident_lookup_result"):
            tool_context.append({
                "text": f"Support Ticket Information: {state['incident_lookup_result']}",
                "source_document": "incident_manager",
                "section": "ticket_lookup"
            })
        
        if state.get("inventory_lookup_result"):
            tool_context.append({
                "text": f"Inventory Information: {state['inventory_lookup_result']}",
                "source_document": "inventory_manager",
                "section": "inventory_lookup"
            })
        
        # Combine: tool results first (higher priority), then RAG results
        combined_context = tool_context + context_chunks
        
        if state.get("user_id"):
            # One call: user-visible answer + memory_proposal self-evaluation
            answer, raw_proposal = agent_memory.generate_with_memory_eval(
                question=state["question"],
                context_chunks=combined_context,
                memory_notes=state.get("memory_notes", []),
                generation_api_url=state["generation_api_url"],
                generation_api_key=state.get("generation_api_key"),
            )
            state["memory_proposal_raw"] = raw_proposal
        else:
            answer = generate_answer(
                question=state["question"],
                context_chunks=combined_context,
                generation_api_url=state["generation_api_url"],
                generation_api_key=state.get("generation_api_key"),
                model_id=state["model_id"]
            )
        
        trace_entry["output_summary"] = {
            "answer_len": len(answer),
            "sources_used": state.get("tools_used", [])
        }
        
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
# Memory Nodes (proposal resolution, recall, proposal creation)
# ============================================================================

def _memory_session(state: AgentState) -> str:
    return state.get("session_id") or state["user_id"]


def memory_resolve_node(state: AgentState) -> AgentState:
    """
    Entry node. If a proposal is pending for this session, the incoming message is
    first classified against it (approve / reject / edit / unclear), logged, and the
    proposal is closed. The rest of the message (if any) continues as a normal question.
    Then relevant approved memories are recalled for this user.
    """
    if not state.get("user_id"):
        return state

    node_name = "memory_resolve"
    trace_entry = {"node": node_name, "timestamp": datetime.now(timezone.utc).isoformat(),
                   "input_summary": {"question_len": len(state.get("question", ""))}}
    store = agent_memory.get_store()
    message = state.get("question", "")
    result = store.decide(_memory_session(state), state["user_id"], message)

    if result is not None:
        state["memory_ack"] = result.ack
        state["memory_status"] = {"proposal_id": result.proposal.id, "outcome": result.status}
        trace_entry["decision"] = result.status.upper()
        trace_entry["output_summary"] = {"proposal_id": result.proposal.id,
                                         "label": result.decision.label,
                                         "confidence": result.decision.confidence}
        state["question"] = result.remainder
        if not result.remainder.strip():
            # The message was only an answer to the proposal: nothing else to ask.
            state["answer"] = result.ack
            state["memory_ack"] = None
    else:
        trace_entry["decision"] = "NO_PENDING"
        trace_entry["output_summary"] = {}

    if state.get("question", "").strip():
        state["memory_notes"] = store.recall(state["user_id"], state["question"])
        trace_entry["output_summary"]["recalled"] = len(state["memory_notes"])

    state["nodes_executed"] = state.get("nodes_executed", []) + [node_name]
    state["trace"] = state.get("trace", []) + [trace_entry]
    return state


def should_continue_after_memory(state: AgentState) -> str:
    """Skip the rest of the graph when the message only answered the proposal."""
    return "end" if state.get("answer") else "validate"


def memory_finalize_node(state: AgentState) -> AgentState:
    """
    Last node. Prepends the outcome of the proposal resolved this turn and, if the model's
    self-evaluation produced a proposal that passes the policy gate, stores it as PENDING
    and appends the confirmation question. It never writes to memory.
    """
    if not state.get("user_id"):
        return state

    node_name = "memory_finalize"
    trace_entry = {"node": node_name, "timestamp": datetime.now(timezone.utc).isoformat(),
                   "input_summary": {"has_raw_proposal": bool(state.get("memory_proposal_raw"))}}
    store = agent_memory.get_store()
    answer = state.get("answer", "")

    if state.get("memory_ack"):
        answer = f"{state['memory_ack']}\n\n{answer}"

    clean, reason = store.screen_proposal(state.get("memory_proposal_raw"), state.get("question", ""),
                                          state["user_id"])
    trace_entry["decision"] = "PROPOSE" if clean else "NO_PROPOSAL"
    trace_entry["output_summary"] = {"reason": reason}
    if clean:
        proposal = store.create_proposal(_memory_session(state), state["user_id"], clean,
                                         state.get("question", ""))
        if proposal:
            answer += agent_memory.format_proposal_question(proposal.content)
            state["memory_status"] = {"proposal_id": proposal.id, "outcome": "pending"}
            trace_entry["output_summary"]["proposal_id"] = proposal.id
        else:
            trace_entry["decision"] = "NO_PROPOSAL"
            trace_entry["output_summary"]["reason"] = "proposal_already_pending"
    elif state.get("memory_proposal_raw"):
        store._audit_blocked(state["user_id"], _memory_session(state), reason)

    state["answer"] = answer
    state["nodes_executed"] = state.get("nodes_executed", []) + [node_name]
    state["trace"] = state.get("trace", []) + [trace_entry]
    return state


# ============================================================================
# Tool Detection & Routing
# ============================================================================

def should_use_tools(question: str) -> dict[str, bool]:
    """
    Analyze question to decide which tools might be needed.
    
    Uses heuristics to detect:
    - Incident/ticket questions: "ticket 482", "status of incident", "support ticket", etc.
    - Inventory questions: "stock of", "do we have", "inventory", "product", "in stock", etc.
    
    Returns dict with keys:
        - incident: bool - true if incident tool might be needed
        - inventory: bool - true if inventory tool might be needed
    """
    q_lower = question.lower().strip()
    
    # Incident patterns
    incident_patterns = [
        r'ticket\s+#?(\d+)',  # "ticket 123", "ticket #123"
        r'incident\s+#?(\d+)',  # "incident 123"
        r'support\s+ticket',
        r'ticket.*status',
        r'status.*ticket',
        r'what.*(?:ticket|incident|support)',
        r'(?:ticket|incident|support).*(?:status|update)',
    ]
    
    # Inventory patterns
    inventory_patterns = [
        r'stock\s+of\s+(\w+)',  # "stock of coffee"
        r'do\s+we\s+have\s+(\w+)',  # "do we have sugar"
        r'inventory\s+for\s+(\w+)',
        r'product\s+(?:availability|stock)',
        r'(?:in\s+stock|available)\s+(\w+)',
        r'how\s+much\s+(\w+)\s+(?:do\s+we\s+have|in\s+stock)',
    ]
    
    incident_match = any(re.search(p, q_lower) for p in incident_patterns)
    inventory_match = any(re.search(p, q_lower) for p in inventory_patterns)
    
    return {
        "incident": incident_match,
        "inventory": inventory_match,
    }


def lookup_incident_tool_node(state: AgentState) -> AgentState:
    """
    Tool node: Look up an incident by ticket ID or search filters.
    
    Extracts ticket ID from question and queries the incident service.
    If ticket found, stores result in state; if not found or service error,
    provides honest fallback response.
    """
    node_name = "lookup_incident"
    timestamp = datetime.now(timezone.utc).isoformat()
    trace_entry = {
        "node": node_name,
        "timestamp": timestamp,
        "input_summary": {"question": state.get("question", "")[:100]},
    }
    
    incident_service_url = state.get("incident_service_url")
    incident_service_token = state.get("incident_service_token", "")
    
    if not incident_service_url:
        logger.warning(f"{node_name}: incident_service_url not configured")
        result = "Service unavailable: incident manager not configured"
        state["incident_lookup_result"] = result
        trace_entry["output_summary"] = {"result": result}
        state["trace"] = state.get("trace", []) + [trace_entry]
        return state
    
    # Extract ticket ID from question
    q_lower = state.get("question", "").lower()
    match = re.search(r'ticket\s+#?(\d+)|incident\s+#?(\d+)', q_lower)
    
    if not match:
        logger.info(f"{node_name}: Could not extract ticket ID from question")
        result = "Could not extract ticket ID from your question"
        state["incident_lookup_result"] = result
        trace_entry["output_summary"] = {"result": result}
        state["trace"] = state.get("trace", []) + [trace_entry]
        return state
    
    ticket_id = int(match.group(1) or match.group(2))
    logger.info(f"{node_name}: Looking up ticket {ticket_id}")
    
    # Call tool to lookup incident
    incident = lookup_incident(ticket_id, incident_service_url, incident_service_token)
    
    if incident:
        result = json.dumps(incident.to_dict())
        logger.info(f"{node_name}: Found ticket {ticket_id}: {incident.status}")
    else:
        result = f"Could not confirm ticket #{ticket_id}'s status right now"
        logger.warning(f"{node_name}: Could not lookup ticket {ticket_id}")
    
    state["incident_lookup_result"] = result
    state["nodes_executed"] = state.get("nodes_executed", []) + [node_name]
    state["tools_used"] = state.get("tools_used", []) + ["incident"]
    
    trace_entry["output_summary"] = {
        "ticket_id": ticket_id,
        "result_type": "incident_found" if incident else "incident_not_found"
    }
    state["trace"] = state.get("trace", []) + [trace_entry]
    
    return state


def lookup_inventory_tool_node(state: AgentState) -> AgentState:
    """
    Tool node: Look up an inventory product by name or ID.
    
    Extracts product name from question and queries the inventory service.
    Returns stock level and availability info.
    """
    node_name = "lookup_inventory"
    timestamp = datetime.now(timezone.utc).isoformat()
    trace_entry = {
        "node": node_name,
        "timestamp": timestamp,
        "input_summary": {"question": state.get("question", "")[:100]},
    }
    
    inventory_service_url = state.get("inventory_service_url")
    inventory_service_token = state.get("inventory_service_token", "")
    
    if not inventory_service_url:
        logger.warning(f"{node_name}: inventory_service_url not configured")
        result = "Service unavailable: inventory manager not configured"
        state["inventory_lookup_result"] = result
        trace_entry["output_summary"] = {"result": result}
        state["trace"] = state.get("trace", []) + [trace_entry]
        return state
    
    # Try to extract product name from question
    q_lower = state.get("question", "").lower()
    match = re.search(
        r'stock\s+of\s+([a-z]+)|do\s+we\s+have\s+([a-z]+)|(?:in\s+stock|available)\s+([a-z]+)',
        q_lower
    )
    
    if not match:
        logger.info(f"{node_name}: Could not extract product name from question")
        result = "Could not extract product name from your question"
        state["inventory_lookup_result"] = result
        trace_entry["output_summary"] = {"result": result}
        state["trace"] = state.get("trace", []) + [trace_entry]
        return state
    
    product_name = match.group(1) or match.group(2) or match.group(3)
    logger.info(f"{node_name}: Looking up inventory for product: {product_name}")
    
    # Search inventory products (since we extracted name, not ID)
    products = search_inventory_products(inventory_service_url=inventory_service_url, 
                                       auth_token=inventory_service_token)
    
    # Find matching product
    matching_product = None
    for product in products:
        if product_name.lower() in product.name.lower() or product_name.lower() == product.name.lower():
            matching_product = product
            break
    
    if matching_product:
        result = json.dumps(matching_product.to_dict())
        logger.info(f"{node_name}: Found product {matching_product.name}: {matching_product.current_stock} in stock")
    else:
        result = f"Could not find product '{product_name}' in inventory"
        logger.warning(f"{node_name}: Could not find product {product_name}")
    
    state["inventory_lookup_result"] = result
    state["nodes_executed"] = state.get("nodes_executed", []) + [node_name]
    state["tools_used"] = state.get("tools_used", []) + ["inventory"]
    
    trace_entry["output_summary"] = {
        "product_name": product_name,
        "result_type": "product_found" if matching_product else "product_not_found"
    }
    state["trace"] = state.get("trace", []) + [trace_entry]
    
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


def should_use_incident_tool(state: AgentState) -> str:
    """
    Decide whether to route to incident lookup tool or check for inventory.
    
    Returns:
        "incident_lookup" if question mentions tickets/incidents
        "check_inventory" if no incident (check for inventory)
        "retrieve" if neither incident nor inventory needed
        "end" if validation failed
    """
    # If validation failed (answer already set), skip to end
    if state.get("answer"):
        return "end"
    
    # Check what tools might be needed
    tool_decision = should_use_tools(state.get("question", ""))
    
    if tool_decision["incident"]:
        return "incident_lookup"
    elif tool_decision["inventory"]:
        return "check_inventory"
    else:
        # Neither incident nor inventory needed; skip tools, go straight to RAG
        return "retrieve"


def should_route_after_incident(state: AgentState) -> str:
    """
    After incident lookup, decide whether to also check inventory or proceed to RAG.
    
    Returns:
        "inventory_lookup" if question also mentions inventory/stock
        "retrieve" otherwise (go straight to RAG)
    """
    tool_decision = should_use_tools(state.get("question", ""))
    
    if tool_decision["inventory"]:
        return "inventory_lookup"
    
    return "retrieve"


def should_generate(state: AgentState) -> str:
    """
    Decide whether to route to generate or handle_no_context after retrieval.
    
    Returns:
        "generate" if context was retrieved, "no_context" if empty
    """
    context_chunks = state.get("context_chunks", [])
    
    if not context_chunks and not state.get("memory_notes"):
        return "no_context"
    
    return "generate"


# ============================================================================
# Graph Construction and Compilation
# ============================================================================

def build_rag_agent_graph():
    """
    Build and compile the RAG agent graph with tool support.
    
    Graph structure (with Part 2 tools):
        validate_question
            ↓ (conditional)
            ├→ lookup_incident (if ticket mentioned)
            │   ↓ (conditional)
            │   ├→ lookup_inventory (if stock also mentioned)
            │   │   ↓
            │   │   └→ retrieve_context
            │   └→ retrieve_context (if only ticket mentioned)
            │
            ├→ lookup_inventory (if stock mentioned, no ticket)
            │   ↓
            │   └→ retrieve_context
            │
            ├→ retrieve_context (RAG, no tools needed)
            │   ↓ (conditional)
            │   ├→ generate_answer → END
            │   └→ handle_no_context → END
            │
            └→ END (if validation failed)
    
    Returns:
        CompiledStateGraph: Compiled graph ready for invocation
        
    Raises:
        ValueError: If graph compilation fails (structural errors)
    """
    workflow = StateGraph(AgentState)
    
    # Add nodes
    workflow.add_node("memory_resolve", memory_resolve_node)
    workflow.add_node("memory_finalize", memory_finalize_node)
    workflow.add_node("validate_question", validate_question)
    workflow.add_node("lookup_incident", lookup_incident_tool_node)
    workflow.add_node("lookup_inventory", lookup_inventory_tool_node)
    workflow.add_node("retrieve_context", retrieve_context_node)
    workflow.add_node("generate_answer", generate_answer_node)
    workflow.add_node("handle_no_context", handle_no_context_node)
    
    # Set entry point
    workflow.set_entry_point("memory_resolve")
    workflow.add_conditional_edges(
        "memory_resolve",
        should_continue_after_memory,
        {"validate": "validate_question", "end": END}
    )
    
    # Main routing from validation: decide which path to take
    workflow.add_conditional_edges(
        "validate_question",
        should_use_incident_tool,
        {
            "incident_lookup": "lookup_incident",
            "check_inventory": "lookup_inventory",
            "retrieve": "retrieve_context",
            "end": END
        }
    )
    
    # After incident lookup, decide whether to also check inventory or proceed to RAG
    workflow.add_conditional_edges(
        "lookup_incident",
        should_route_after_incident,
        {
            "inventory_lookup": "lookup_inventory",
            "retrieve": "retrieve_context"
        }
    )
    
    # After inventory lookup, go to RAG retrieve
    workflow.add_edge("lookup_inventory", "retrieve_context")
    
    # RAG flow
    workflow.add_conditional_edges(
        "retrieve_context",
        should_generate,
        {
            "generate": "generate_answer",
            "no_context": "handle_no_context"
        }
    )
    
    # Terminal edges
    workflow.add_edge("generate_answer", "memory_finalize")
    workflow.add_edge("handle_no_context", "memory_finalize")
    workflow.add_edge("memory_finalize", END)
    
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
    model_id: str = "meta-llama/Llama-2-7b-chat-hf",
    user_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> dict:
    """
    Execute the RAG agent graph end-to-end.

    When user_id is given, long-term memory is active (recall, self-evaluation, proposal
    resolution). Without it the agent is stateless, as before.
    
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
        "user_id": user_id,
        "session_id": session_id,
        "memory_notes": [],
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
