# RAG BRIEFING — Brasaland Knowledge Base

## Executive Summary

Brasaland's sales team, location managers, and administrative staff spend hours locating answers to recurring questions about operations: "What's our refund policy?", "How do we handle damaged goods?", "What's the procedure for accessing supplier contacts?", "What are the allergen guidelines for our menu items?"

These answers exist in scattered policies, procedures, and catalogs — but finding them takes time, creates bottlenecks, and forces people to interrupt managers or search through documents manually.

**You are building a knowledge assistant that lets staff ask questions in natural language and get reliable, authoritative answers immediately.**

## 1. Target Audience & Use Cases

| Role | Use Case | Priority |
|------|----------|----------|
| **Sales/Frontline Staff** | "Can I offer a discount for a bulk order?", "What payment terms do we have for wholesale?", "How do I handle a customer complaint about food quality?" | High |
| **Location Manager** | "What's the procedure for inventory recount?", "Who do I contact for a supplier dispute?", "What documentation is required for a refund?" | High |
| **Administrative Coordinator** | "List all our suppliers and their categories", "What's our policy on credit terms?", "Where are my contact sheets?" | Medium |
| **HR/Onboarding** | "What training documents should a new manager complete?", "What are the safety procedures?" | Medium |

## 2. Company Knowledge Base: Source Documents

You will index **4 Brasaland source documents** that live in `docs/company-knowledge-base/`:

### Source Document 1: **Company Policies & Standards** (`brasaland-policies.md`)
- Refund and return policies (time windows, conditions, exclusions)
- Discount authority levels (who can approve discounts, by amount/category)
- Damage and spoilage handling procedures
- Payment terms and credit policies
- General operational standards and compliance rules

**Audience:** Managers, Sales, Administrative Staff  
**Key Sections:** Refunds, Discounts, Damage Handling, Payment Terms, Compliance

### Source Document 2: **Location Operations Procedures** (`brasaland-locations.md`)
- Inventory management and recount procedures
- Opening and closing checklists
- Stock threshold alerts and ordering procedures
- Location-specific supplier contacts and delivery schedules
- Emergency procedures and escalation paths

**Audience:** Location Managers, Inventory Staff  
**Key Sections:** Inventory, Ordering, Supplier Contacts, Procedures, Escalation

### Source Document 3: **Supplier Directory & Catalogs** (`brasaland-suppliers.md`)
- Complete supplier list with contact details, minimum orders, payment terms
- Product catalogs by supplier (meats, vegetables, sauces, beverages, packaging)
- Quality standards and inspection criteria per supplier
- Pricing and volume discounts
- Special items and lead times

**Audience:** Procurement, Location Managers, Sales  
**Key Sections:** Supplier List, Contact Info, Product Catalog, Pricing, Quality Standards

### Source Document 4: **Menu & Product Information** (`brasaland-menu.md`)
- Menu items and descriptions
- Allergen information and dietary restrictions
- Ingredient lists by dish
- Suggested selling points and upsells
- Availability by location

**Audience:** Sales, Frontline Staff, Servers  
**Key Sections:** Menu, Allergens, Ingredients, Selling Points

## 3. Qdrant Collection Schema

**Collection Name:** `brasaland-knowledge`  
**Embedding Model:** [4Geeks Free Embeddings Model - e.g., `nomic-embed-text` or Instructor model]  
**Embedding Dimension:** 384 (or as provided by the embeddings model)  
**Distance Metric:** `Cosine`

### Payload Fields (Stored with Each Chunk)

| Field | Type | Description | Example |
|-------|------|-------------|---------|
| `text` | String | The chunk body (used to assemble the prompt) | "Refunds must be requested within 30 days of purchase..." |
| `source_document` | String | Which of the 4 source documents this came from | `brasaland-policies`, `brasaland-locations`, `brasaland-suppliers`, `brasaland-menu` |
| `section` | String | The heading/section this chunk belongs to | `Refund Policy`, `Inventory Procedures`, `Supplier Contacts` |
| `company` | String | Always `brasaland` | `brasaland` |
| `language` | String | Document language | `es`, `en` |
| `chunk_index` | Integer | Sequential chunk number within the document | 0, 1, 2, ... |

## 4. Chunking Strategy

**Goal:** Split documents into semantic chunks that answer one question or explain one concept clearly, without splitting rules or procedures in half.

**Strategy:**
- **Chunk on headings first:** Use markdown headings (H2 and H3) as natural boundaries
- **Avoid splitting procedures:** If a procedure has substeps, keep them together
- **Overlap:** 1-2 sentences of overlap between consecutive chunks to maintain context
- **Size:** Target 300–500 tokens per chunk (approximately 200–400 words), adjusted by content:
  - Supplier contact lists may be shorter (100 tokens) but information-dense
  - Procedures and policies may be longer (500+ tokens) to stay self-contained
- **Post-processing:** If a chunk is > 1000 tokens, split on sub-headings or logical breaks

**Examples:**
- ✓ Chunk: "Refund Policy — Time Limit: Refunds must be requested within 30 days. Conditions: ... Documentation Required: ..."
- ✗ Chunk: "Refunds can be requested within 30 days" (incomplete; cuts off documentation requirements)
- ✓ Chunk: "Supplier: García Meats (Colombia). Contact: Lucía García. Phone: +57 ... Min Order: ..."
- ✗ Chunk: Entire supplier catalog in one chunk (too large; reduces retrieval precision)

## 5. Audience Voice & Response Style

The knowledge assistant must answer **in the voice of a helpful operational manager**, not a search engine. It should:

- **Be direct and actionable:** "Here's what you do:" rather than listing fragments
- **Cite the source:** "According to our Location Operations Procedures, ..."
- **Know the audience:** Adjust formality/detail based on role (sales vs. manager vs. HR)
- **Never invent facts:** If the knowledge base doesn't have an answer, say so honestly
  - "I don't see a policy for that in our current documentation. Contact Mariana (ops lead) for clarification."
- **Encourage follow-up:** "If you need to escalate, here's who to contact..."

**Example Response (Good):**
> "Yes, you can authorize a 10% discount on bulk orders under $500. Here's how: Check our **Discount Authority Levels** policy — location managers can approve discounts up to $500 without escalation. Document the discount in the POS notes with the reason (bulk order). That's it. If the order is larger or your location is in a pilot program, escalate to Felipe (ops director)."

**Example Response (Bad):**
> "Discount policy. Managers. Up to $500." ← Too terse, not actionable

## 6. Generation Model & LLM Configuration

- **Generation Model:** [4Geeks Free Generation Model - e.g., Llama 2, Mistral, or as assigned]
- **Model ID:** Store separately from the embeddings model ID in environment variables
- **Temperature:** 0.3–0.5 (favor accuracy over creativity)
- **Max Tokens:** 500 (keep answers concise but complete)
- **Stop Tokens:** Encourage the model to cite sources and avoid speculation

**System Prompt Template:**
```
You are a helpful operational assistant for Brasaland, a restaurant chain with locations in Colombia and Florida.
Answer questions using ONLY the provided context from our company knowledge base.
If the context doesn't contain the answer, say "I don't have that information in my knowledge base" and suggest a contact.
Answer in a friendly but professional tone, suitable for location managers, sales staff, and administrative teams.
Always cite which document or section your answer comes from.
Keep answers concise (1-2 paragraphs max) unless more detail is needed.
```

## 7. Retrieval & Similarity Thresholds

- **Top-K Results:** Retrieve up to 5 chunks at query time
- **Minimum Similarity Score:** 0.4 (cosine similarity)
  - Tuned by Recall@3 evaluation (see Phase 5b)
  - Adjust during eval phase if too many false positives or false negatives
- **Fallback Strategy:** If no results above 0.4, the LLM must respond honestly that the knowledge base has no relevant information

## 8. Test Queries for Evaluation (Phase 5b)

The evaluation set covers all 4 source documents and common use cases:

```json
{
  "test_queries": [
    {
      "question": "Can I authorize a discount for a bulk order?",
      "source_document": "brasaland-policies",
      "expected_section": "Discount Authority Levels"
    },
    {
      "question": "What's our refund policy for damaged goods?",
      "source_document": "brasaland-policies",
      "expected_section": "Refund and Return Policies"
    },
    {
      "question": "How do I order inventory from García Meats?",
      "source_document": "brasaland-suppliers",
      "expected_section": "Supplier Directory"
    },
    {
      "question": "What are the opening procedures for my location?",
      "source_document": "brasaland-locations",
      "expected_section": "Opening Checklist"
    },
    {
      "question": "Which menu items contain peanuts?",
      "source_document": "brasaland-menu",
      "expected_section": "Allergen Information"
    },
    {
      "question": "What's the minimum order for packaging supplies?",
      "source_document": "brasaland-suppliers",
      "expected_section": "Pricing and Volume Discounts"
    },
    {
      "question": "How do I escalate a supplier dispute?",
      "source_document": "brasaland-locations",
      "expected_section": "Escalation Paths"
    },
    {
      "question": "What ingredients are in the house sauce?",
      "source_document": "brasaland-menu",
      "expected_section": "Ingredient Lists"
    }
  ]
}
```

## 9. Success Criteria

- ✓ **Phase 1 (Data):** All 4 source documents successfully indexed into Qdrant with correct metadata
- ✓ **Phase 2 (Pipeline):** `retrieve()` returns chunks with min_score filtering; `query()` generates answers via LLM
- ✓ **Phase 3 (API):** POST /knowledge/query returns model-generated answers only (no raw chunks)
- ✓ **Phase 4 (UI):** Staff can type a question and see a generated answer in the backoffice
- ✓ **Phase 5 (Tests):** Unit tests pass; retrieve() excludes low-similarity results
- ✓ **Phase 5b (Eval):** Recall@3 ≥ 80% across test queries
- ✓ **Phase 6 (Design Doc):** Diagram + explanation of RAG flow, chunking strategy, model choices

## 10. Notes & Constraints

- **Language:** Source documents may be in English and Spanish; ensure chunking preserves language metadata
- **Source Authority:** The knowledge base is the source of truth for operational procedures. Any discrepancies between source docs are resolved by the team lead before indexing
- **No PII:** Do not include employee names, customer details, or sensitive personal data in source documents
- **Idempotent Setup:** Re-running `setup()` should not duplicate chunks (use deterministic point IDs or clear-and-reload strategy)
- **Modular Design:** Each responsibility (setup, embed, retrieve, query, API, UI) lives in its own function/file for easy swapping later

