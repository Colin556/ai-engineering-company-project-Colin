# Brasaland RAG Implementation Design

**Last Updated:** 2026-12-16  
**Author:** AI Engineering Team  
**Status:** Implemented

---

## 1. Executive Summary

Brasaland's RAG system enables staff to query the company knowledge base in natural language and receive authoritative, AI-generated answers. Rather than searching through scattered documents, frontline staff, managers, and coordinators can ask questions like:

- "Can I authorize a discount for a bulk order?"
- "What's our refund policy?"
- "How do I order from García Meats?"
- "What ingredients are in the house sauce?"

The system returns answers grounded in company policies, procedures, supplier information, and menu data—never raw search results or made-up information.

---

## 2. End-to-End RAG Flow

```
┌─────────────────────────────────────────────────────────────────────┐
│ SOURCE KNOWLEDGE CORPUS (docs/company-knowledge-base/)               │
│ ├─ brasaland-policies.md        (Policies, discounts, refunds)      │
│ ├─ brasaland-locations.md       (Procedures, inventory, escalation) │
│ ├─ brasaland-suppliers.md       (Supplier directory, catalogs)      │
│ └─ brasaland-menu.md            (Menu, allergens, ingredients)      │
└─────────────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────────────┐
│ PHASE 1: DATA PREPARATION (data/process/rag.py → rag_setup.py)      │
│                                                                       │
│ • DocumentChunker: Split documents into semantic chunks by heading   │
│ • Target: 300-500 tokens per chunk (200-400 words)                  │
│ • Avoid splitting procedures, rules, or lists in half               │
│ • Preserve section context and chunk metadata                        │
└─────────────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────────────┐
│ PHASE 2: EMBEDDING & INDEXING                                        │
│                                                                       │
│ • embed_text_via_api(): Call embeddings service (Hugging Face API)  │
│ • Model: nomic-embed-text (384-dim vectors, free tier)              │
│ • Generate vector for each chunk                                     │
│ • deterministic_point_id(): SHA256-based ID prevents duplicates     │
│ • Payload: text, source_document, section, company, language,       │
│            chunk_index                                               │
│ • Upsert to Qdrant collection: brasaland-knowledge                  │
└─────────────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────────────┐
│ QDRANT VECTOR DATABASE (services: qdrant, port 6333)                │
│                                                                       │
│ Collection: brasaland-knowledge                                      │
│ ├─ Distance Metric: Cosine Similarity                                │
│ ├─ Vector Dimension: 384                                             │
│ ├─ Points: ~100-200 chunks from all source documents                │
│ └─ Payload: Metadata for each chunk (text, source, section, etc.)   │
└─────────────────────────────────────────────────────────────────────┘
                            │
                            ▼ Query Time
┌─────────────────────────────────────────────────────────────────────┐
│ PHASE 3: RETRIEVAL (services/api/rag_pipeline.py)                   │
│                                                                       │
│ 1. User submits question via POST /knowledge/query                  │
│ 2. retrieve(): Embed query using same embeddings service            │
│ 3. Search Qdrant for top-5 nearest neighbors (cosine distance)      │
│ 4. Filter: Exclude any chunk with score < 0.4                      │
│ 5. Return: Payload dicts (text, source, section, etc.)             │
└─────────────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────────────┐
│ PHASE 4: PROMPT ASSEMBLY & GENERATION                                │
│                                                                       │
│ • Assemble context: Cited chunks with source document/section info  │
│ • Build system prompt: Operational assistant, cite sources, stay    │
│   factual                                                            │
│ • Build user message: Question + context + explicit instruction     │
│   to answer only from context                                        │
│                                                                       │
│ generate_answer():                                                   │
│   • Call generation LLM API (Llama 2, Mistral, or similar)          │
│   • Model: Free tier from 4Geeks (meta-llama/Llama-2-7b-chat)      │
│   • Temperature: 0.3 (favor accuracy over creativity)               │
│   • Max tokens: 500                                                  │
│   • Returns: Final answer string (NEVER raw chunks)                 │
└─────────────────────────────────────────────────────────────────────┘
                            │
                            ▼
┌─────────────────────────────────────────────────────────────────────┐
│ CLIENT RESPONSE                                                       │
│                                                                       │
│ POST /knowledge/query                                                │
│ Response: { "answer": "<generated answer from LLM>" }              │
│                                                                       │
│ Example:                                                             │
│ "Yes, you can authorize a 10% discount on bulk orders under $500.   │
│  According to our Discount Authority Levels policy, location        │
│  managers can approve discounts up to $500 without escalation.      │
│  Document the discount in the POS notes with the reason (bulk       │
│  order). If the order is larger or your location is in a pilot      │
│  program, escalate to Felipe (ops director)."                       │
└─────────────────────────────────────────────────────────────────────┘
```

---

## 3. Data Preparation & Chunking Strategy

### 3.1 Source Documents

| Document | Purpose | Size | Sections |
|----------|---------|------|----------|
| **brasaland-policies.md** | Company-wide rules, discounts, refunds, payment terms | ~8 KB | 5 major sections |
| **brasaland-locations.md** | Location operations, inventory procedures, escalation | ~11 KB | 6 major sections |
| **brasaland-suppliers.md** | Supplier directory, contacts, catalogs, pricing | ~13 KB | 4 major sections + product tables |
| **brasaland-menu.md** | Menu items, ingredients, allergens, selling points | ~11 KB | 3 major sections + allergen matrix |

**Total Knowledge Base:** ~43 KB of markdown; expands to ~100-200 chunks after semantic splitting

### 3.2 Chunking Approach

**Algorithm:** Markdown heading-based chunking with semantic merging

1. **Identify boundaries:** H2 headings (`##`) mark major section breaks
   - Each H2 section becomes the foundation for one or more chunks

2. **Preserve subsections:** H3 headings (`###`) provide subsection context
   - Subsections stay together unless they exceed ~600 tokens
   - H3 heading text is prepended to H2 context for chunk metadata

3. **Target size:** 300–500 tokens per chunk (~200–400 words)
   - Measured via simple word split tokenization
   - Larger chunks (500–600 tokens) are acceptable if they form self-contained procedures or lists
   - Oversized chunks (>1000 tokens) are split on sub-headings or logical breaks

4. **Avoid splitting rules:** No sentence or rule is cut in half
   - Procedures with substeps stay together
   - Allergen warnings stay with ingredient lists
   - Supplier contact info stays with supplier description

**Example:**

```
Input (Markdown):
## Refund and Return Policies

### Time Limit for Refunds
Refunds must be requested within **30 days of purchase**.
...

### Conditions for Refund Approval
A refund is eligible if:
- The product was not consumed at time of request
- The product is in original packaging
...

Output (Chunks):
Chunk 1: "Refunds must be requested within 30 days of purchase. ..."
         section: "Time Limit for Refunds"

Chunk 2: "A refund is eligible if: - The product was not consumed ..."
         section: "Conditions for Refund Approval"
```

### 3.3 Deterministic Point IDs

**Problem:** Re-running `setup()` might duplicate chunks in Qdrant.

**Solution:** Generate point IDs using SHA256 hash of (source_document, chunk_index, text[:100]):

```python
key = f"{source_doc}:{chunk_index}:{text[:100]}"
point_id = int(hashlib.sha256(key.encode()).hexdigest()[:16], 16)
```

**Idempotency:** The same chunk always gets the same ID. If `setup()` is re-run:
- Existing points with the same ID are updated (not duplicated)
- New chunks get new IDs
- No manual cleanup required

---

## 4. Embeddings & Vector Database

### 4.1 Embedding Model

**Model:** `nomic-embed-text` (via Hugging Face Inference API)  
**Provider:** 4Geeks free tier (supports 100+ students)  
**Dimension:** 384  
**Cost:** $0 (free tier, rate-limited)

**Configuration:**
```bash
EMBEDDING_API_URL=https://api-inference.huggingface.co/models/nomic-ai/nomic-embed-text-v1-5
EMBEDDING_API_KEY=<your-hugging-face-api-key>
```

**Key Properties:**
- Context window: Up to 2048 tokens
- Lightweight: 109M parameters, suitable for fast retrieval
- Multilingual: Works with English and Spanish
- Semantic: Understands operational language (discount, refund, supplier, etc.)

**Usage:**
- **Index time:** Every chunk is embedded once during `setup()`
- **Query time:** User question is embedded using the same model
- **Consistency:** Always use the same embeddings model for indexing and querying

### 4.2 Qdrant Vector Database

**Service:** Docker container (`qdrant/qdrant:latest`)  
**Port:** 6333 (REST), 6334 (gRPC)  
**Collection:** `brasaland-knowledge`

**Configuration:**
```yaml
qdrant:
  image: qdrant/qdrant:latest
  ports:
    - "6333:6333"
    - "6334:6334"
  environment:
    QDRANT_API_KEY: brasaland-secret-key
  volumes:
    - qdrant_data:/qdrant/storage
```

**Collection Schema:**
- **Distance Metric:** Cosine similarity (best for text embeddings)
- **Vector Size:** 384 (matches embeddings model)
- **Payload Fields:**
  - `text` (string): The chunk content
  - `source_document` (string): One of 4 source docs
  - `section` (string): H2/H3 heading context
  - `company` (string): Always "brasaland"
  - `language` (string): "en" or "es"
  - `chunk_index` (integer): Position in document

**Data Flow:**
1. `setup()` creates/recreates collection
2. DocumentChunker produces chunks
3. Each chunk is embedded → vector
4. PointStruct (ID, vector, payload) is upserted
5. Query time: `search()` retrieves top-k by cosine distance

---

## 5. Retrieval & Generation LLM

### 5.1 Retrieval Process

**Function:** `retrieve(question, qdrant_client, k=5, min_score=0.4)`

1. **Embed query:** Call embeddings API with user question → 384-dim vector
2. **Search Qdrant:** Find top-5 nearest neighbors by cosine distance
3. **Filter:** Keep only results with score ≥ 0.4
4. **Return:** Payload dicts (text, source_document, section, etc.)

**Similarity Threshold:** `min_score=0.4` (cosine)
- **Tuned by:** Recall@3 evaluation (see Phase 5b)
- **Trade-off:**
  - Too high (0.7+): Miss relevant documents (low recall)
  - Too low (0.1): Include noise (low precision)
  - 0.4: Empirically balanced for operational queries

**Example Retrieval:**
```
Query: "How do I authorize a discount?"

Retrieved (ranked by similarity):
1. brasaland-policies / Discount Authority Levels (score: 0.91)
   "Location managers and above are authorized to approve discounts up to $500..."
   
2. brasaland-policies / Discount Authority Levels (score: 0.87)
   "Regional managers and district leads may approve discounts $500–$2,000..."
   
3. brasaland-menu / Suggested Selling Points (score: 0.52)
   "Many of our customers order 2–3 sauces with their meat..."
   
(Chunk #3 included because score 0.52 > threshold 0.4; may be noise)
```

### 5.2 Generation LLM

**Model:** `meta-llama/Llama-2-7b-chat-hf` (Llama 2 Chat)  
**Provider:** 4Geeks free tier (via Hugging Face Inference API)  
**Parameters:** 7B  
**Cost:** $0 (free tier)

**Configuration:**
```bash
GENERATION_API_URL=https://api-inference.huggingface.co/models/meta-llama/Llama-2-7b-chat-hf
GENERATION_API_KEY=<your-hugging-face-api-key>
GENERATION_MODEL_ID=meta-llama/Llama-2-7b-chat-hf
```

**Generation Settings:**
- **Temperature:** 0.3 (favor accuracy over creativity)
- **Max tokens:** 500 (keep answers concise but complete)
- **Top-p (nucleus sampling):** 0.9 (default)
- **Repetition penalty:** 1.0 (default)

**System Prompt:**
```
You are a helpful operational assistant for Brasaland, a restaurant chain 
with locations in Colombia and Florida.

Answer questions using ONLY the provided context from our company knowledge base.

If the context doesn't contain the answer, say "I don't have that information 
in my knowledge base" and suggest a contact if applicable.

Answer in a friendly but professional tone, suitable for location managers, 
sales staff, and administrative teams.

Always cite which document or section your answer comes from.

Keep answers concise (1-2 paragraphs max) unless more detail is needed.
```

**User Prompt Template:**
```
Context from our knowledge base:

{retrieved_chunks_formatted}

---

Question: {user_question}

Please answer the question using only the context above.
```

### 5.3 Why Separate Models?

- **Embeddings model** (nomic-embed-text): Lightweight, optimized for semantic search
- **Generation model** (Llama 2 Chat): Heavy, optimized for language generation

Using the same model for both would:
- ❌ Waste computational resources (generation models are oversized for embedding)
- ❌ Increase latency (larger model = slower retrieval)
- ❌ Increase cost (larger model = more expensive API calls)

Separating them allows:
- ✓ Fast, cheap embedding for retrieval
- ✓ High-quality generation for final answer
- ✓ Easy swapping of either component later (agent needs both separately)

---

## 6. Query Endpoint: POST /knowledge/query

**Route:** `POST /api/knowledge/query`  
**Handler:** `services/api/routers/knowledge.py`  
**Imported by:** `services/api/main.py`

**Request:**
```json
{
  "question": "Can I authorize a discount for a bulk order?"
}
```

**Response:**
```json
{
  "answer": "Yes, you can authorize a 10% discount on bulk orders under $500. Here's how: Check our **Discount Authority Levels** policy — location managers can approve discounts up to $500 without escalation. Document the discount in the POS notes with the reason (bulk order). That's it. If the order is larger or your location is in a pilot program, escalate to Felipe (ops director)."
}
```

**Status Codes:**
- **200 OK:** Answer generated successfully
- **400 Bad Request:** Missing configuration (EMBEDDING_API_URL, etc.)
- **500 Internal Server Error:** Retrieval or generation failed

**Key Guarantees:**
1. ✓ **Answer is always generated by the LLM** (never raw chunks returned to client)
2. ✓ **Raw chunks are never sent to the client** (only the final answer string)
3. ✓ **Fallback when no context found:** LLM responds honestly ("I don't have that information...")
4. ✓ **Chunking and generation logic are separate** (can be swapped independently)

---

## 7. Unit Tests

**File:** `tests/pipelines/test_rag.py`

**Test Classes:**

| Test Class | Purpose | Key Tests |
|-----------|---------|-----------|
| `TestRetrieve` | Test vector search + filtering | Returns scored points, filters by min_score, handles empty results |
| `TestGenerateAnswer` | Test LLM generation | Calls generation API, handles no context, never returns raw chunks |
| `TestQuery` | Test end-to-end flow | Orchestrates retrieve + generate, returns string answer |
| `TestDocumentChunker` | Test markdown parsing | Splits on headings, ignores empty sections, deterministic IDs are consistent |

**Run tests:**
```bash
cd services/api
python -m pytest ../../tests/pipelines/test_rag.py -v
```

**Mock Strategy:**
- Qdrant client: Mock with `Mock()` and return pre-defined `ScoredPoint` objects
- Embeddings API: Mock `embed_text_via_api()` to return dummy vectors
- Generation LLM: Mock `requests.post()` to return dummy responses

**Benefits:**
- ✓ Tests run in CI without external dependencies
- ✓ No Qdrant, no Hugging Face API calls during tests
- ✓ Fast (< 1 second per test)
- ✓ Deterministic (same results every run)

---

## 8. Retrieval Evaluation: Recall@3

**File:** `docs/rag/test-queries.json`

**Methodology:**
1. **10 test queries** covering all 4 source documents
2. **Diverse intents:** Policy lookup, operational procedures, allergen info, supplier contacts
3. **Metric:** Recall@3 = % of queries where the correct chunk is in top-3 results
4. **Target:** ≥ 80% (8/10 queries must retrieve relevant content in top 3)

**Test Queries by Document:**
- brasaland-policies: 3 queries (refunds, discounts, payment terms)
- brasaland-locations: 3 queries (opening procedures, inventory, escalation)
- brasaland-suppliers: 2 queries (ordering, pricing)
- brasaland-menu: 2 queries (allergens, ingredients)

**Evaluation Procedure:**
```bash
# Pseudo-code for Recall@3 evaluation
for query in test_queries:
    retrieved = retrieve(query.question, k=3)
    is_relevant = any(
        chunk.source_document == query.source_document
        and chunk.section == query.expected_section
        for chunk in retrieved
    )
    recall_count += is_relevant

recall_at_3 = recall_count / len(test_queries)
assert recall_at_3 >= 0.80, f"Recall@3 failed: {recall_at_3}"
```

**Tuning min_score:**
If Recall@3 < 0.80:
1. Lower `min_score` threshold (e.g., from 0.4 to 0.3) to retrieve more results
2. Re-evaluate
3. If still < 0.80, review chunking strategy (may need smaller chunks)

If Recall@3 > 0.95:
1. Raise `min_score` threshold (e.g., from 0.4 to 0.5) to filter noise
2. Re-evaluate
3. Verify precision doesn't suffer (irrelevant results stay out)

---

## 9. UI Query Interface

**Location:** `uis/backoffice/pages/knowledge.tsx` (Next.js page)

**Features:**
- Text input for question
- Submit button
- Loading state (spinner/skeleton while waiting for API)
- Error state (clear error message if API fails)
- Answer display (formatted markdown, citations)
- Light/Dark mode support (using existing backoffice design system)

**Example Component Flow:**
```
User types question
     ↓
Click "Ask"
     ↓
Show loading spinner
     ↓
POST /api/knowledge/query
     ↓
Receive { answer: "..." }
     ↓
Display answer (markdown)
```

**Styling:** Reuse components from existing backoffice (e.g., Card, Button, Input from shadcn/ui or project design system)

---

## 10. Deployment & Configuration

### 10.1 Environment Variables

```bash
# .env
QDRANT_HOST=qdrant
QDRANT_PORT=6333
RAG_COLLECTION_NAME=brasaland-knowledge

# 4Geeks Free Tier (Hugging Face)
EMBEDDING_API_URL=https://api-inference.huggingface.co/models/nomic-ai/nomic-embed-text-v1-5
EMBEDDING_API_KEY=<your-hf-api-key>

GENERATION_API_URL=https://api-inference.huggingface.co/models/meta-llama/Llama-2-7b-chat-hf
GENERATION_API_KEY=<your-hf-api-key>
GENERATION_MODEL_ID=meta-llama/Llama-2-7b-chat-hf
```

### 10.2 Docker Compose Integration

Qdrant is added to `docker-compose.yml`:
```yaml
qdrant:
  image: qdrant/qdrant:latest
  ports:
    - "6333:6333"
  environment:
    QDRANT_API_KEY: brasaland-secret-key
  volumes:
    - qdrant_data:/qdrant/storage
  networks:
    - platform
```

### 10.3 Setup on First Run

Manual setup (run once):
```bash
cd services/api
python rag_setup.py
```

Automatic (optional, integrate into startup):
```python
# In main.py lifespan or startup hook
from rag_setup import setup_qdrant

@asynccontextmanager
async def lifespan(_: FastAPI):
    # ... existing code ...
    
    # Initialize RAG if not already done
    try:
        setup_qdrant(
            knowledge_base_path="docs/company-knowledge-base",
            embedding_api_url=os.getenv("EMBEDDING_API_URL"),
            ...
        )
    except Exception as e:
        logger.warning(f"RAG setup failed: {e}")
    
    yield
```

---

## 11. Summary: Modular Architecture

| Responsibility | Location | Function/Class |
|---|---|---|
| **Chunking + Indexing** | `services/api/rag_setup.py` | `DocumentChunker`, `setup_qdrant()` |
| **Retrieval + Generation** | `services/api/rag_pipeline.py` | `retrieve()`, `generate_answer()`, `query()` |
| **HTTP Endpoint** | `services/api/routers/knowledge.py` | `POST /knowledge/query` |
| **Unit Tests** | `tests/pipelines/test_rag.py` | Test classes for all functions |
| **Evaluation Queries** | `docs/rag/test-queries.json` | 10 test queries for Recall@3 |
| **Design Doc** | `docs/rag/rag-design.md` | This file |

**Why This Design?**
- ✓ Each responsibility is in its own function (setup, embed, retrieve, generate, query)
- ✓ Swappable: Can replace Qdrant with another vector DB, change embedding model, change LLM
- ✓ Testable: Mocked components allow unit tests without external services
- ✓ Maintainable: Future developers understand data flow and can modify any step independently
- ✓ Extensible: Easy to add logging, caching, analytics to any step

---

## 12. Future Enhancements

- **Caching:** Cache embeddings for repeated queries (reduce API calls)
- **Analytics:** Log queries and answers for quality monitoring
- **Feedback:** Allow users to rate answer quality (yes/no thumbs)
- **Reranking:** Use cross-encoder model to rerank top-5 for better precision
- **Conversational Memory:** Add conversation history for follow-up questions
- **Multilingual:** Extend to Spanish source documents (already have language metadata)
- **LangGraph Agent:** Use retrieve() and generate_answer() as steps in a larger agent
