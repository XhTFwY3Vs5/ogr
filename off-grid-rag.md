# Project: `ogr` (Off-Grid RAG) — Off-Grid CLI Decision-Support & Research System

## 1. Objective & Design Constraints
Build a **CLI-only** (no GUI, no web UI) off-grid research and decision-support tool designed for military-style rapid problem-solving across medical, construction, environmental, and general wiki knowledge (e.g., *"If I construct a house at 4,000 ft MSL, what aspect is best for solar and geothermal maximization?"*).

### Hard Constraints
* **Split-Pipeline Architecture:** Heavy document parsing and LightRAG knowledge-graph extraction happen **on-grid** via a cheap, fast cloud LLM API. Querying happens **100% off-grid** on a local laptop.
* **Target Off-Grid Hardware:** Intel i5 CPU, 16GB+ RAM, weak/no discrete GPU (assume CPU-only or minimal VRAM inference).
* **Embedding Parity (CRITICAL):** Both the on-grid ingestion worker and the off-grid CLI **must** use the exact same local embedding model (`nomic-embed-text`, 768-dim via Ollama or local sentence-transformers) so vector spaces stay identical across syncs. Never use a cloud embedding API.
* **Dual Retrieval Engine:** Pair **LightRAG** (cross-topic synthesis via knowledge graph + vectors) with **SQLite FTS5** (instant, zero-LLM, zero-hallucination exact keyword search for dosages, R-values, wiring gauges, etc.).
* **Dual CLI Workflow:** Support both one-off stateless lookups (`ogr "query"`) and persistent multi-turn interactive sessions (`ogr chat`), plus raw zero-LLM keyword search (`ogr search "query"`).

---

## 2. Repository Structure
Create the following Python project layout:

```text
ogr/
├── pyproject.toml              # Dependencies & CLI entrypoint (`ogr = ogr.cli:app`)
├── .env.example                # Cloud API keys (ingest only), paths, Ollama host
├── ingest/
│   ├── __init__.py
│   ├── parser.py               # Multi-format -> Markdown (PDF, HTML, TXT, MD, DOCX)
│   ├── fts_index.py            # SQLite FTS5 chunk indexer (exact keyword fallback)
│   ├── rag_index.py            # On-grid LightRAG ingestion (cloud LLM + local embed)
│   └── run_ingest.py           # CLI/cron runner: watches/scans `inbox/` -> updates `data/`
├── ogr/
│   ├── __init__.py
│   ├── config.py               # Shared settings, paths, Ollama num_ctx / temperature
│   ├── fts.py                  # Off-grid SQLite FTS5 query helper
│   ├── rag.py                  # Off-grid LightRAG query wrapper (Ollama LLM + local embed)
│   ├── prompts.py              # System prompt enforcing citations & low hallucination
│   └── cli.py                  # Typer + Rich CLI (`ask`, `chat`, `search`, `sync`, `stats`)
├── data/                       # Syncable database directory (gitignored)
│   ├── lightrag_store/         # LightRAG GraphML, NanoVectorDB, KV JSON files
│   ├── fts.db                  # SQLite FTS5 database with chunk metadata
│   └── sources/                # Normalized Markdown copies for exact citation lookup
├── inbox/                      # Dropzone for new raw files to ingest (on-grid)
└── tests/
    └── test_smoke.py           # End-to-end smoke test (FTS5 + LightRAG mock/real)

3. Tech Stack & Dependencies
 * Python: >=3.11
 * CLI & UI: typer, rich, prompt-toolkit (for REPL history in chat mode)
 * RAG Engine: lightrag-hku (using default file-based storage in data/lightrag_store/)
 * Local LLM & Embeddings: ollama (HTTP client against http://localhost:11434)
 * Document Parsing (ingest only): pymupdf4llm (fast, light PDF->MD), beautifulsoup4 + markdownify (HTML->MD), python-docx (DOCX->MD). Keep docling optional via extra dependency to avoid heavy bloat unless needed.
 * Keyword Search: Built-in Python sqlite3 with FTS5 virtual table (porter unicode61 tokenizer).
 * Sync: Shell out to rclone (configurable remote in .env).
4. Implementation Specifications
A. Document Normalization (ingest/parser.py)
 * Support .txt, .md, .pdf, .html/.htm, and .docx.
 * Convert every file to clean UTF-8 Markdown, preserving headers and tables where possible.
 * Save normalized Markdown to data/sources/<sha256_prefix>_<sanitized_name>.md and skip already-ingested files by tracking file SHA-256 hashes in a documents table inside data/fts.db.
 * Prepend a standard metadata header to each normalized document:
   ---
source_file: <original filename>
doc_id: <sha256_prefix>
ingested_at: <ISO-8601 UTC>
category: <inferred from subfolder under inbox/, e.g., medical, construction, wiki>
---

B. SQLite FTS5 Index (ingest/fts_index.py & ogr/fts.py)
Create data/fts.db with:
 * documents (doc_id TEXT PRIMARY KEY, sha256 TEXT UNIQUE, source_file TEXT, category TEXT, ingested_at TEXT, normalized_path TEXT)
 * chunks_fts USING fts5(doc_id UNINDEXED, source_file UNINDEXED, category UNINDEXED, section_header, content, tokenize='porter unicode61')
Chunking rules:
 * Split Markdown on ## / ### headers first, then cap chunks at ~1,200 characters with ~150-character overlap.
 * ogr/fts.py must support BM25-ranked queries returning snippet() excerpts, source_file, category, and section_header.
C. On-Grid LightRAG Ingestion (ingest/rag_index.py)
 * Entity/Relationship Extraction LLM: OpenAI-compatible async endpoint configured via env vars:
   * INGEST_LLM_BASE_URL (e.g., Gemini OpenAI-compat, DeepSeek, or OpenRouter)
   * INGEST_LLM_API_KEY
   * INGEST_LLM_MODEL (e.g., gemini-2.5-flash or deepseek-chat)
 * Embedding Function: Local Ollama nomic-embed-text (embedding_dim=768, max_token_size=8192).
 * Working Directory: data/lightrag_store/.
 * Expose a clean async def ingest_documents(paths: list[Path]) that inserts normalized Markdown with its metadata header so entities retain source provenance.
 * Provide clear error logging per file so one malformed PDF does not abort a batch run.
D. Off-Grid Query Engine (ogr/rag.py & ogr/config.py)
 * Query LLM: Local Ollama model configured via QUERY_LLM_MODEL (default: qwen3:8b; note llama3.1:8b or gemma4:12b as alternatives if RAM allows).
 * Embedding Model: Local Ollama nomic-embed-text (MUST match ingestion).
 * Mandatory Ollama Options:
   * num_ctx: 16384 (configurable via OLLAMA_NUM_CTX; prevents silent truncation of LightRAG's injected context).
   * temperature: 0.1 (configurable via OLLAMA_TEMP; prioritize faithful synthesis over creativity).
   * keep_alive: 5m (configurable via OLLAMA_KEEP_ALIVE; set to 0 to free RAM/save battery immediately after queries).
 * Default LightRAG Query Mode: hybrid (combines local entity context + global topic context). Allow --mode local|global|hybrid|naive override.
E. System Prompt & Citation Rules (ogr/prompts.py)
Enforce a concise, military-brief style:
 * Lead with the Bottom Line Up Front (BLUF) in 1–2 sentences.
 * Follow with bulleted technical specifics, numbers, and trade-offs.
 * Cite source_file (and section/category when available) inline for factual claims.
 * Explicitly state "Insufficient data in local database" rather than guessing when retrieved context does not support an answer.
F. CLI Commands (ogr/cli.py)
Use typer with rich Markdown rendering to the terminal:
 * ogr "question" (default command, alias ogr ask "question")
   * Runs LightRAG hybrid query (plus optional top-3 FTS5 hits appended to context if --with-fts flag is set).
   * Streams or prints formatted Markdown response and exits.
 * ogr chat
   * Persistent terminal REPL using prompt-toolkit with conversation history.
   * Supports slash commands:
     * /save <path.md> — export the current session transcript to Markdown.
     * /search <terms> — run an instant FTS5 keyword lookup mid-chat.
     * /mode <local|global|hybrid|naive> — switch LightRAG query mode.
     * /clear — reset conversation history.
     * /exit — quit.
 * ogr search "exact terms" [--limit 5] [--category medical]
   * Zero-LLM, zero-Ollama SQLite FTS5 search. Prints verbatim matching chunks + source filenames in <50ms.
 * ogr sync
   * Runs rclone sync <RCLONE_REMOTE> ./data (or --dry-run preview) to pull updated databases when on-grid.
 * ogr stats
   * Prints total indexed documents, FTS5 chunk count, database disk size, and configured Ollama models (and checks if Ollama is reachable).
5. Configuration (.env.example)
# Shared paths
OGR_DATA_DIR=./data
OGR_INBOX_DIR=./inbox

# Ollama (Used for embeddings on-grid + LLM/embeddings off-grid)
OLLAMA_HOST=http://localhost:11434
EMBED_MODEL=nomic-embed-text
QUERY_LLM_MODEL=qwen3:8b
OLLAMA_NUM_CTX=16384
OLLAMA_TEMP=0.1
OLLAMA_KEEP_ALIVE=5m

# On-grid Ingestion LLM (OpenAI-compatible)
INGEST_LLM_BASE_URL=[https://api.deepseek.com/v1](https://api.deepseek.com/v1)
INGEST_LLM_API_KEY=your_api_key_here
INGEST_LLM_MODEL=deepseek-chat

# Off-grid Sync
RCLONE_REMOTE=remote:ogr-data

6. Build Order (For the Implementing LLM)
Execute in order, verifying each step before moving on:
 * Scaffold project: pyproject.toml, .env.example, ogr/config.py, directory structure.
 * Build ingest/parser.py & ingest/fts_index.py: Test converting a sample .txt and .md file into data/sources/ and querying via ogr/fts.py.
 * Build ingest/rag_index.py & ingest/run_ingest.py: Wire up LightRAG with OpenAI-compatible cloud extraction LLM + local Ollama nomic-embed-text embeddings.
 * Build ogr/rag.py & ogr/prompts.py: Wire up off-grid querying with Ollama (num_ctx=16384, temperature=0.1) and BLUF + citation prompting.
 * Build ogr/cli.py: Implement ask, chat, search, sync, and stats.
 * Add tests/test_smoke.py: Verify SHA-256 deduplication, FTS5 BM25 retrieval, and CLI help/stats output without requiring live cloud API keys.


