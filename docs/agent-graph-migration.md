# LangGraph RAG Agent: Migration Guide (Part 1)

## Overview

This document describes the migration of the Brasaland RAG system from a monolithic `query()` function to an explicit, traceable LangGraph state machine. The migration makes the reasoning flow visible, testable, and extensible without rewriting the core retrieval and generation logic.

## Architecture

### From Black Box to Explicit State Machine

**Before (Monolithic):**
```
query(question) → retrieve() + generate() → answer
                  ↑ Opaque step
                  
No visibility into decisions, no way to test retrieve/generate independently
```

**After (LangGraph):**
```
question
  ↓
validate_question (node)
  ↓
retrieve_context (node) ← reuses retrieve() from rag_pipeline.py
  ↓
[conditional: has context?]
  ├→ generate_answer (node) ← reuses generate_answer() from rag_pipeline.py
  └→ handle_no_context (node)
  ↓
answer + trace + nodes_executed
```

### Key Design Decisions

1. **Serializable State Only**: The `AgentState` contains only JSON-serializable fields (strings, lists, dicts). Non-serializable objects like `QdrantClient` are created fresh in nodes, not stored in state. This enables checkpointing and resumption.

2. **Separate Retrieve and Generate Nodes**: The monolithic `query()` function is not used. Instead:
   - `retrieve_context` node calls `retrieve()` and returns context chunks
   - `generate_answer` node calls `generate_answer()` with context already retrieved
   - This keeps the flow explicit and testable

3. **Real Conditional Edges**: Not just a fixed sequence:
   - After validation: skip to END if question is empty
   - After retrieval: route to `handle_no_context` if no chunks found, else to `generate_answer`
   - This enables intelligent routing without hardcoded flow

4. **Comprehensive Tracing**: Every run produces a queryable trace showing:
   - Which nodes executed, in order
   - Timestamps
   - Input and output summaries for each node
   - Routing decisions and errors
   - Nodes can be evaluated independently using traces

5. **Graph Compilation at Startup**: The graph is compiled once and reused. Structural errors (unconnected nodes, mistyped state fields) are caught at initialization, not during execution.

## File Structure

```
services/api/
├── agent_graph.py              # Graph definition, nodes, compilation (NEW)
├── routers/
│   └── agent.py                # POST /agent/query endpoint (NEW)
├── rag_pipeline.py             # Existing retrieve(), generate_answer(), query()
├── rag_setup.py                # Existing setup(), embed functions
└── main.py                      # Updated to include agent_router

tests/pipelines/
├── test_rag.py                 # Existing RAG tests (12 tests, all pass)
├── test_agent_graph.py         # Agent graph evals (12 evals, all pass) (NEW)
└── conftest.py                 # Pytest configuration (NEW)
```

## State Definition

```python
class AgentState(TypedDict):
    # Input
    question: str
    
    # Configuration (strings only - no client objects)
    collection_name: str
    embedding_api_url: str
    embedding_api_key: Optional[str]
    generation_api_url: str
    generation_api_key: Optional[str]
    model_id: str
    
    # Retrieved context
    context_chunks: list[dict]
    
    # Final answer
    answer: str
    
    # Trace of execution
    trace: list[dict]  # [{node, timestamp, input_summary, output_summary}, ...]
    
    # Nodes that ran
    nodes_executed: list[str]
```

## Nodes

### 1. `validate_question(state: AgentState) -> AgentState`
**Responsibility**: Validate input.
**Routing**: Empty question → END with error. Valid question → retrieve.
**Trace**: Records decision (ACCEPT/REJECT_EMPTY) and question length.

### 2. `retrieve_context_node(state: AgentState) -> AgentState`
**Responsibility**: Call `retrieve()` to find relevant chunks.
**Reuses**: `retrieve()` from rag_pipeline.py with question already in state.
**Routing**: Always proceeds to generate decision.
**Trace**: Records chunks_retrieved count and average similarity score.

### 3. `generate_answer_node(state: AgentState) -> AgentState`
**Responsibility**: Call `generate_answer()` to create a response.
**Reuses**: `generate_answer()` from rag_pipeline.py with context already retrieved.
**Input**: question (from state) + context_chunks (populated by retrieve node).
**Trace**: Records answer length.

### 4. `handle_no_context_node(state: AgentState) -> AgentState`
**Responsibility**: Generate honest "no information found" response when retrieve returns empty.
**Routing**: Only reached if context_chunks is empty.
**Trace**: Records "no_context" reason and answer length.

## Conditional Edges

### `should_retrieve(state) → str`
- Returns `"retrieve"` if validate_question succeeded (no answer set yet)
- Returns `"end"` if validation failed (answer already set to error)

### `should_generate(state) → str`
- Returns `"generate"` if context_chunks is non-empty
- Returns `"no_context"` if context_chunks is empty

## Endpoint

### `POST /agent/query`

**Request:**
```json
{
  "question": "What is Brasaland's inventory policy?"
}
```

**Response:**
```json
{
  "answer": "Brasaland uses an inventory system to manage ingredients...",
  "nodes_executed": [
    "validate_question",
    "retrieve_context",
    "generate_answer"
  ],
  "trace": [
    {
      "node": "validate_question",
      "timestamp": "2026-12-16T23:03:01.123456",
      "input_summary": {"question_len": 42},
      "output_summary": {"question_len": 42},
      "decision": "ACCEPT"
    },
    {
      "node": "retrieve_context",
      "timestamp": "2026-12-16T23:03:02.345678",
      "input_summary": {"question_len": 42},
      "output_summary": {"chunks_retrieved": 2, "avg_score": 0.87}
    },
    {
      "node": "generate_answer",
      "timestamp": "2026-12-16T23:03:04.567890",
      "input_summary": {"question_len": 42, "context_chunks": 2},
      "output_summary": {"answer_len": 156}
    }
  ],
  "context_chunks_count": 2
}
```

## Evaluation (Evals)

Evals live in `tests/pipelines/test_agent_graph.py` and cover:

1. **Empty Question Routing** (TestAgentRoutingEmptyQuestion)
   - Verify empty questions are rejected at validate_question
   - Only validate_question node runs
   - Answer indicates error

2. **Valid Flow with Context** (TestAgentRoutingWithContext)
   - Valid question runs all 3 nodes: validate → retrieve → generate
   - Context chunks are retrieved and used
   - Answer is generated from context

3. **No Context Scenario** (TestAgentRoutingNoContext)
   - When retrieve returns empty, route to handle_no_context, NOT generate
   - Answer acknowledges lack of knowledge
   - Nodes executed: validate → retrieve → handle_no_context

4. **Answer Grounding** (TestAnswerGrounding)
   - Answer must be grounded in company knowledge base
   - Uses known Brasaland facts (14 locations, grilled foods, inventory system)
   - Verifies answer cites source facts

5. **Trace Completeness** (TestTraceCompleteness)
   - Every run produces queryable trace
   - Each entry has: node, timestamp (ISO 8601), input_summary, output_summary
   - Timestamps and summaries are complete

6. **Configuration Validation** (TestConfigurationValidation)
   - Missing embedding_api_url raises ValueError upfront
   - Missing generation_api_url raises ValueError upfront
   - No silent failures at runtime

7. **Graph Compilation** (TestGraphCompilation)
   - Graph compiles successfully on first use
   - Compilation is a singleton (not recompiled)
   - Compilation catches structural errors early

8. **End-to-End Integration** (TestEndToEndIntegration)
   - Full flow with mocked APIs works
   - retrieve() and generate_answer() both called
   - Final answer, trace, and nodes_executed all populated

9. **Retrieve Node Separation** (TestRetrievalNodeSeparation)
   - retrieve_context node calls retrieve(), not the monolithic query()
   - Nodes execute in correct order
   - Each function called exactly once

**Run all evals:**
```bash
pytest tests/pipelines/test_agent_graph.py -v
```

## Backward Compatibility

The existing `/knowledge/query` endpoint and `query()` function are **unchanged**. The new `/agent/query` endpoint coexists alongside the old one:

- `/knowledge/query` → old monolithic approach (still works)
- `/agent/query` → new LangGraph approach (new, with trace)

No existing code is broken. This is a migration, not a replacement, in Part 1.

## Tracing and Debugging

Every run produces a trace that shows:
1. **Which nodes ran** and in what order (nodes_executed)
2. **Routing decisions** (e.g., "has context?" → generate vs no_context)
3. **Input/output summaries** (not full data, just key metrics)
4. **Timestamps** (ISO 8601 format for debugging timing issues)
5. **Errors** (captured per node with error message)

**Traces can be used for:**
- Validating that routing worked correctly
- Debugging why a question was answered a certain way
- Testing node behavior independently (mocking upstream nodes)
- Detecting bottlenecks (timestamps show which nodes are slow)

## Usage Example

```python
from agent_graph import run_rag_agent
import os

result = run_rag_agent(
    question="How many locations does Brasaland have?",
    collection_name="brasaland-knowledge",
    embedding_api_url=os.getenv("EMBEDDING_API_URL"),
    embedding_api_key=os.getenv("EMBEDDING_API_KEY"),
    generation_api_url=os.getenv("GENERATION_API_URL"),
    generation_api_key=os.getenv("GENERATION_API_KEY"),
    model_id="meta-llama/Llama-2-7b-chat-hf"
)

print(f"Answer: {result['answer']}")
print(f"Nodes executed: {result['nodes_executed']}")
print(f"Context chunks: {len(result['context_chunks'])}")
print(f"Trace: {json.dumps(result['trace'], indent=2)}")
```

## Next Steps (Part 2)

With the explicit graph in place, Part 2 will:
1. Add a new tool (e.g., policy search, real-time data lookup)
2. Add a conditional edge deciding when to use the new tool
3. Extend the state if needed
4. Write evals verifying the new tool is called appropriately
5. All without touching the core retrieve/generate flow

The graph structure makes this addition straightforward: add a node, add an edge, add evals. No reshuffling of existing logic.

## Test Results

```
tests/pipelines/test_rag.py ...................... 12 PASSED
tests/pipelines/test_agent_graph.py .............. 12 PASSED
========================================= 24 PASSED ==========
```

All existing RAG behavior is preserved. All agent graph behavior is validated.

## Configuration

The agent graph respects the same environment variables as the existing RAG system:
- `RAG_COLLECTION_NAME` (default: "brasaland-knowledge")
- `EMBEDDING_API_URL` (required)
- `EMBEDDING_API_KEY` (optional)
- `GENERATION_API_URL` (required)
- `GENERATION_API_KEY` (optional)
- `GENERATION_MODEL_ID` (default: "meta-llama/Llama-2-7b-chat-hf")

## Dependencies

Added to `services/api/requirements.txt`:
- `langgraph>=0.0.60`
- `langchain>=0.1.0`

Install with:
```bash
pip install -r services/api/requirements.txt
```

## Troubleshooting

### "Graph not compiled" error
- Ensure `langgraph` is installed: `pip install langgraph`
- Call `get_compiled_graph()` once at startup to catch errors early

### "State is not serializable" error
- Never store non-JSON objects in AgentState (no QdrantClient, functions, etc.)
- Create them fresh in nodes, not in state

### "Node not connected" error
- Ensure all nodes have outgoing edges (either to another node or to END)
- Check that conditional edges are properly defined

### Empty trace
- Ensure the graph is invoked with `config={"configurable": {"thread_id": "..."}}` for checkpointing
- Traces are populated as nodes run, check that nodes are actually executing

## References

- LangGraph docs: https://github.com/langchain-ai/langgraph
- LangChain docs: https://python.langchain.com
- Brasaland company briefing: `Context Files/Brasaland_BRIEFING.md`
- RAG design: `docs/rag/rag-design.md`
