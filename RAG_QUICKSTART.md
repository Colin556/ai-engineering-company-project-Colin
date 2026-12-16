# Getting Started with Brasaland RAG System

This guide walks you through setting up, testing, and using the RAG knowledge base system.

---

## 📋 Quick Start (5 Minutes)

### 1. Install Dependencies

```bash
cd services/api
uv add qdrant-client requests markdown
```

Or with pip:
```bash
pip install qdrant-client requests markdown
```

### 2. Configure Environment

Add to `.env`:
```bash
# Qdrant Vector Database
QDRANT_HOST=localhost
QDRANT_PORT=6333
QDRANT_API_KEY=brasaland-secret-key
RAG_COLLECTION_NAME=brasaland-knowledge

# Embeddings (Free tier)
EMBEDDING_API_URL=https://api-inference.huggingface.co/models/nomic-ai/nomic-embed-text-v1-5
EMBEDDING_API_KEY=<your-hugging-face-api-key>

# Generation LLM (Free tier)
GENERATION_API_URL=https://api-inference.huggingface.co/models/meta-llama/Llama-2-7b-chat-hf
GENERATION_API_KEY=<your-hugging-face-api-key>
GENERATION_MODEL_ID=meta-llama/Llama-2-7b-chat-hf

# Knowledge base location
KNOWLEDGE_BASE_PATH=docs/company-knowledge-base
```

**Get API keys for free:**
1. Sign up at [huggingface.co](https://huggingface.co)
2. Create an API token (Settings → Access Tokens)
3. Use the same token for both EMBEDDING and GENERATION (they're on the same platform)

### 3. Start Qdrant

```bash
docker-compose up -d qdrant
```

Verify:
```bash
curl http://localhost:6333/health
# Should return: {"status":"ok"}
```

### 4. Index the Knowledge Base

```bash
cd services/api
python rag_setup.py
```

Output:
```
Processing brasaland-policies.md...
Processing brasaland-locations.md...
Processing brasaland-suppliers.md...
Processing brasaland-menu.md...
✓ Setup complete: 150 chunks indexed into 'brasaland-knowledge'
```

### 5. Start the API

```bash
cd services/api
uvicorn main:app --reload --port 8000
```

### 6. Test the Endpoint

```bash
curl -X POST http://localhost:8000/api/knowledge/query \
  -H "Content-Type: application/json" \
  -d '{"question": "Can I authorize a discount for a bulk order?"}'
```

Response:
```json
{
  "answer": "Yes, you can authorize a 10% discount on bulk orders under $500. Here's how: Check our **Discount Authority Levels** policy — location managers can approve discounts up to $500 without escalation. Document the discount in the POS notes with the reason (bulk order). That's it. If the order is larger or your location is in a pilot program, escalate to Felipe (ops director)."
}
```

---

## 🧪 Running Tests

```bash
cd /workspaces/ai-engineering-company-project-Colin/services/api
python -m pytest ../../tests/pipelines/test_rag.py -v
```

Expected output:
```
tests/pipelines/test_rag.py::TestRetrieve::test_retrieve_returns_scored_points PASSED
tests/pipelines/test_rag.py::TestRetrieve::test_retrieve_filters_by_min_score PASSED
tests/pipelines/test_rag.py::TestRetrieve::test_retrieve_returns_empty_on_no_results PASSED
tests/pipelines/test_rag.py::TestGenerateAnswer::test_generate_answer_calls_lm PASSED
tests/pipelines/test_rag.py::TestGenerateAnswer::test_generate_answer_handles_no_context PASSED
tests/pipelines/test_rag.py::TestGenerateAnswer::test_generate_answer_never_returns_raw_chunks PASSED
tests/pipelines/test_rag.py::TestQuery::test_query_orchestrates_retrieve_and_generate PASSED
tests/pipelines/test_rag.py::TestQuery::test_query_returns_string_answer PASSED
tests/pipelines/test_rag.py::TestDocumentChunker::test_chunker_splits_by_heading PASSED
tests/pipelines/test_rag.py::TestDocumentChunker::test_chunker_ignores_empty_sections PASSED
tests/pipelines/test_rag.py::TestDocumentChunker::test_deterministic_point_id_is_consistent PASSED
tests/pipelines/test_rag.py::TestDocumentChunker::test_deterministic_point_id_differs_for_different_input PASSED

======================== 12 passed in 0.45s =========================
```

---

## 📚 Knowledge Base Structure

The RAG system indexes 4 markdown documents from `docs/company-knowledge-base/`:

### 1. Policies (`brasaland-policies.md`)
**Who should read:** Managers, Sales, Administrative staff  
**Topics:** Refunds, discounts, payment terms, compliance

**Example questions:**
- "What's your refund policy?"
- "Can I offer a discount?"
- "What payment terms do you have?"

### 2. Locations (`brasaland-locations.md`)
**Who should read:** Location managers, inventory staff  
**Topics:** Inventory procedures, checklists, escalation

**Example questions:**
- "What's the opening procedure?"
- "How do I order inventory?"
- "How do I escalate a supplier dispute?"

### 3. Suppliers (`brasaland-suppliers.md`)
**Who should read:** Procurement, location managers  
**Topics:** Supplier contacts, catalogs, pricing

**Example questions:**
- "How do I order from García Meats?"
- "What suppliers do we have?"
- "What are the pricing discounts?"

### 4. Menu (`brasaland-menu.md`)
**Who should read:** Sales, frontline staff, servers  
**Topics:** Menu items, allergens, ingredients

**Example questions:**
- "Which items contain peanuts?"
- "What ingredients are in the house sauce?"
- "What menu items are vegan?"

---

## 🔧 Troubleshooting

### "EMBEDDING_API_URL not set in environment"
**Solution:** Add to `.env` and restart the API
```bash
EMBEDDING_API_URL=https://api-inference.huggingface.co/models/nomic-ai/nomic-embed-text-v1-5
EMBEDDING_API_KEY=<your-api-key>
```

### "Failed to connect to Qdrant at localhost:6333"
**Solution:** Start Qdrant service
```bash
docker-compose up -d qdrant
docker logs brasaland-qdrant  # Check logs
```

### "No chunks retrieved (empty answer)"
**Possible causes:**
1. `min_score` threshold too high (0.4 → 0.3)
2. Knowledge base not indexed (run `python rag_setup.py`)
3. Question is about something not in the docs

**Check by querying directly:**
```python
from rag_pipeline import retrieve, get_qdrant_client
import os

client = get_qdrant_client()
results = retrieve(
    "your question here",
    client,
    embedding_api_url=os.getenv("EMBEDDING_API_URL"),
    k=5,
    min_score=0.3  # Lower threshold to debug
)
print(f"Found {len(results)} results")
for r in results:
    print(f"  - {r['source_document']}: {r['section']} (score: {r.get('score', 'N/A')})")
```

### "LLM returns: 'Connection timeout'"
**Causes:** Hugging Face API is slow (free tier has rate limits)  
**Solution:** 
1. Wait and retry (rate limit is per minute)
2. Upgrade to paid tier
3. Use a local LLM (e.g., Ollama) instead

---

## 📊 Evaluating Quality (Recall@3)

The system includes 10 test queries in `docs/rag/test-queries.json` to evaluate retrieval quality.

**Metric:** Recall@3 = % of test queries where the correct chunk appears in top-3 results  
**Target:** ≥ 80% (8/10 queries)

**Manual evaluation:**
```bash
cd /workspaces/ai-engineering-company-project-Colin

# Read test queries
cat docs/rag/test-queries.json | jq '.test_queries[] | "\(.id): \(.question)"'

# Test one query
curl -X POST http://localhost:8000/api/knowledge/query \
  -H "Content-Type: application/json" \
  -d '{"question": "Can I authorize a discount for a bulk order?"}'

# Count how many test queries have the right answer
# If 8+/10 have correct chunks in top 3: ✅ Recall ≥ 80%
```

---

## 🎯 Key Files Reference

| File | Purpose |
|------|---------|
| `Context Files/Brasaland_RAG_BRIEFING.md` | High-level RAG briefing (target audience, documents, schema) |
| `docs/company-knowledge-base/*.md` | Source knowledge documents (4 markdown files) |
| `services/api/rag_setup.py` | Chunking + Qdrant indexing |
| `services/api/rag_pipeline.py` | Retrieval + LLM generation functions |
| `services/api/routers/knowledge.py` | FastAPI endpoint |
| `services/api/main.py` | Integrates the knowledge router |
| `tests/pipelines/test_rag.py` | Unit tests (mocked) |
| `docs/rag/rag-design.md` | Complete technical design document |
| `docs/rag/test-queries.json` | 10 evaluation queries |
| `RAG_IMPLEMENTATION_SUMMARY.md` | High-level implementation overview |

---

## 🚀 Next Steps

### Short-term
1. ✅ Deploy the API to your environment
2. ✅ Run the unit tests to verify functionality
3. ✅ Evaluate Recall@3 (should be ≥ 80%)

### Medium-term
1. Build the UI (Next.js page in backoffice)
2. Set up monitoring/logging for queries
3. Collect user feedback on answer quality

### Long-term
1. Add conversational memory (track question history)
2. Use LangGraph agent for multi-turn workflows
3. Extend to Spanish source documents
4. Add caching for repeated queries

---

## 📞 Support

For questions about:
- **Retrieval quality:** Check `docs/rag/rag-design.md` sections 4-5
- **API integration:** See `services/api/routers/knowledge.py`
- **Chunking strategy:** Read `docs/rag/rag-design.md` section 3
- **Deployment:** Check `RAG_IMPLEMENTATION_SUMMARY.md` section on configuration

---

## ✨ You're All Set!

Your Brasaland RAG system is ready to serve intelligent, authoritative answers to your team. No more searching through scattered documents — just ask a question and get a clear, cited answer.
