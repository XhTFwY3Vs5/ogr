# `ogr` — Off-Grid RAG (Your Offline Research & Reference Assistant)

`ogr` turns a folder of manuals, guides, PDFs, Word documents, and notes into a **100% offline, searchable knowledge base** you can use on a laptop with no internet connection.

Think of it as **two tools in one**:

1. **Instant Exact Search (`ogr search`):** Looks up exact numbers, dosages, wiring gauges, or R-values in milliseconds—without using AI at all, so it never guesses or invents numbers.
2. **Offline AI Research Assistant (`ogr "question"` / `ogr chat`):** Connects ideas across multiple documents (for example, *"If I build a house at 4,000 ft elevation, what slope and direction is best for solar and geothermal?"*), gives a short **Bottom Line Up Front (BLUF)** answer, and cites the exact files it read.

---

## How It Works (At a Glance)

`ogr` uses a **split-pipeline** design: heavy document reading happens once while you have internet (or in fast keyword-only mode offline), and all day-to-day searching and chatting happens **100% off-grid** on your laptop.

```text
  [1. PREPARE (Online or Keyword-Only)]
  Put PDFs, Word docs, EPUBs, HTML, Markdown, or TXT files into inbox/
        │
        ▼
  python -m ingest.run_ingest
        │
        ├──► data/fts.db          (Exact keyword index — instant, no AI)
        └──► data/lightrag_store/ (Knowledge graph + vectors for AI Q&A)

  [2. RESEARCH (100% Off-Grid — No Internet Needed)]
  ogr search "R-19"         ──► Instant verbatim matches (<50ms, no AI)
  ogr "your question"       ──► One-off AI answer with source citations
  ogr chat                  ──► Multi-turn interactive research session

  [3. OPTIONAL TWO-MACHINE SYNC]
  Online PC: rclone sync ./data remote:ogr-data
  Field Laptop: ogr sync --dry-run   (preview)  ──►  ogr sync (pull)
```

---

## Quick Start (Step-by-Step for Beginners)

You do **not** need to be a programmer to set this up. Follow these steps in order in your terminal (Terminal on macOS/Linux, or PowerShell on Windows).

### What You Need Before Starting

- **A computer:** Windows, macOS, or Linux. For AI answers, **16 GB RAM** is recommended (no dedicated graphics card required). For exact keyword search only, any standard PC works.
- **Python 3.11 or newer:** Download from [python.org](https://www.python.org/downloads/) (on Windows, check **"Add Python to PATH"** during installation).
- **Ollama** (free local AI runner): Download from [ollama.com](https://ollama.com). Only needed if you want AI answers (`ogr ask` / `ogr chat`).
- **Optional — An API key for full AI indexing:** A low-cost cloud LLM key (such as DeepSeek, Gemini, or OpenRouter) is used *only* when indexing new documents into the knowledge graph. You can skip this at first and try `ogr` in 2 minutes using keyword-only mode (`--fts-only`).

### Step 1: Install Ollama & Download the Local AI Models

*(Skip this step if you only want exact keyword search for now.)*

Install Ollama from [ollama.com](https://ollama.com), make sure it is running, and download two local models:

```bash
ollama pull nomic-embed-text
ollama pull qwen3:8b
```

- **`nomic-embed-text`** converts text into numeric meanings so `ogr` can find related passages. **Important:** Both the machine that indexes documents and the laptop that searches them must use this exact same embedding model.
- **`qwen3:8b`** is the local AI model that reads your retrieved notes and writes answers offline. `ogr` automatically disables thinking mode (`think=False`) for `qwen3*` models and translates structured JSON `response_format` requests to Ollama's native `format` option so CPU-only keyword extraction and answers stay fast instead of stalling in long chain-of-thought reasoning. (If your laptop has extra RAM, you can switch this later in `.env` to alternatives like `llama3.1:8b` or `gemma4:12b`.)

### Step 2: Download & Install `ogr`

Clone the repository and create an isolated Python environment (`.venv`) so `ogr` does not interfere with anything else on your computer:

**macOS / Linux:**

```bash
git clone https://github.com/XhTFwY3Vs5/ogr.git
cd ogr
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

**Windows (PowerShell):**

```powershell
git clone https://github.com/XhTFwY3Vs5/ogr.git
cd ogr
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .
```

> **Tip:** Whenever you open a new terminal window later, activate `.venv` again (`source .venv/bin/activate` on macOS/Linux, or `.venv\Scripts\Activate.ps1` on Windows) before running `ogr`.

### Step 3: Create Your Settings File (`.env`)

Copy the example configuration file:

**macOS / Linux:**
```bash
cp .env.example .env
```

**Windows (PowerShell):**
```powershell
Copy-Item .env.example .env
```

Now choose how you want to start:

- **Option A — Try in 2 minutes (No API key needed):** Leave `.env` as-is and use the `--fts-only` flag in Step 5 for instant keyword search.
- **Option B — Full AI Knowledge Graph + Q&A:** Open `.env` in any text editor and fill in your cloud extraction provider under `# On-grid Ingestion LLM`:
  ```env
  INGEST_LLM_BASE_URL=https://api.deepseek.com/v1
  INGEST_LLM_API_KEY=your_real_api_key_here
  INGEST_LLM_MODEL=deepseek-chat
  ```
  *(Any OpenAI-compatible endpoint works, including DeepSeek, Gemini OpenAI-compat, or OpenRouter.)*

### Step 4: Add Your Documents to `inbox/`

Create an `inbox/` folder (if it doesn't exist yet) and drop your reference files inside.

Supported formats:
- **PDF** (`.pdf`)
- **Word** (`.docx`)
- **EPUB** (`.epub`)
- **Web pages** (`.html`, `.htm`)
- **Markdown & plain text** (`.md`, `.txt`)

**Organize by subfolder to tag categories automatically:**
```text
inbox/
├── medical/
│   └── wilderness_first_aid.pdf      --> tagged category: medical
├── construction/
│   └── cabin_insulation_guide.md     --> tagged category: construction
└── solar_notes.txt                   --> tagged category: general
```

### Step 5: Index Your Documents

Run the ingestion script to normalize your files and build the local databases inside `data/`:

- **Full AI + Keyword Indexing** (requires Ollama running with `nomic-embed-text` and a valid `INGEST_LLM_API_KEY` in `.env`):
  ```bash
  python -m ingest.run_ingest
  ```

- **Keyword-Only Indexing** (100% offline, no API key or Ollama needed):
  ```bash
  python -m ingest.run_ingest --fts-only
  ```

- **Agent-Harness Indexing** (Free — works in Freebuff, Claude Code, Antigravity, etc. with no cloud API key):
  1. Make sure Ollama is running locally with `nomic-embed-text`.
  2. Open your coding agent in this repo and type:
     ```text
     ingest inbox
     ```
  The agent reads [AGENTS.md](AGENTS.md), extracts entities and relationships using its own model, and commits them directly into `data/lightrag_store/` via `ingest.agent_ingest`. *(Note: ad-supported harnesses such as Freebuff process workspace files on their servers, so reserve this option for non-sensitive manuals and testing.)*

**Safe to re-run anytime:** `ogr` tracks each file's SHA-256 fingerprint. Unchanged files are skipped automatically, and if you edit a file in `inbox/` and re-run, the old version is cleanly replaced. If any LightRAG document failed on an earlier run (marked `"failed"` in `kv_store_doc_status.json`), re-running `python -m ingest.run_ingest` automatically clears its failed status entry and retries it. Per-file successes, skips, warnings, and failed items needing a re-run are also recorded in `data/ingest.log`.

### Step 6: Verify & Start Researching!

Check that your database is ready:
```bash
ogr stats
```

Try an instant zero-AI keyword search:
```bash
ogr search "R-19"
```

Ask an AI research question (requires Step 1 + full ingestion):
```bash
ogr "What wall insulation R-value is recommended for cold climates?"
```

Or launch an interactive multi-turn chat session:
```bash
ogr chat
```

---

## Everyday Command Guide

### 1. Ask a One-Off Question: `ogr "question"` or `ogr ask "question"`

Ask a question and get a concise, **Bottom Line Up Front (BLUF)** answer followed by bulleted specifics and inline source citations (like `[cabin_guide.md | Wall Insulation | construction]`). If your local documents do not cover the topic, `ogr` is instructed to say `"Insufficient data in local database"` instead of guessing.

```bash
ogr "How should I size solar panels for a 4,000 ft elevation cabin?"
ogr ask "How should I size solar panels for a 4,000 ft elevation cabin?" --with-fts
ogr "Summarize water purification methods" --mode global
```

**Options:**
- `--mode`, `-m` *(default: `hybrid`)*:
  - `hybrid`: Combines specific details and big-picture themes (best default).
  - `local`: Focuses on specific entities, numbers, and local facts.
  - `global`: Focuses on broad summaries across many documents.
  - `naive`: Simple chunk-based vector search without graph traversal.
- `--with-fts`: Appends the top 3 exact SQLite FTS5 keyword matches as extra reference context—great when your question includes exact part numbers, dosages, or codes.

---

### 2. Interactive Research Chat: `ogr chat`

Starts a persistent terminal conversation with arrow-key input history and multi-turn memory (up to the most recent 6 turn pairs are sent to LightRAG so your 16 GB laptop stays fast, while the full transcript is kept in memory for `/save`).

```bash
ogr chat
ogr chat --mode hybrid --with-fts
```

**In-Session Slash Commands:**

| Command | What It Does |
| :--- | :--- |
| `/search <terms>` | Runs an instant, **zero-AI** keyword search right inside your chat without altering conversation memory. |
| `/mode <local\|global\|hybrid\|naive>` | Switches the AI retrieval mode mid-conversation (or shows the current mode if no argument is given). |
| `/save <path.md>` | Saves the entire conversation transcript (with timestamp, mode, and model header) to a Markdown file. |
| `/clear` | Clears the current conversation memory and transcript to start a fresh topic. |
| `/exit` | Exits the chat session cleanly (you can also press `Ctrl+D`). |

- Press **`Ctrl+C`** to cancel a line you are typing without closing the chat.
- Your command history is saved outside `data/` at `~/.ogr_chat_history`, so syncing `data/` never wipes your prompt history.

---

### 3. Instant Exact Keyword Search: `ogr search`

Searches your indexed documents directly using SQLite FTS5—**zero AI, zero Ollama, zero network calls, and under 50 ms**. Hyphens and technical terms like `R-19`, `12-AWG`, or `4,000 ft MSL` are safely escaped so they never cause syntax errors.

```bash
ogr search "R-19"
ogr search "amoxicillin dosage" --category medical --limit 5
```

**Options:**
- `--limit`, `-n` *(default: `5`)*: Maximum number of matching snippets to show.
- `--category`, `-c`: Filter results to a specific `inbox/<category>/` folder name.

---

### 4. Sync Databases Between Machines: `ogr sync`

If you prepare your `data/` folder on a fast home/office computer and carry a separate off-grid laptop into the field, `ogr sync` safely pulls updated databases from your configured `rclone` remote into your local `data/` directory.

```bash
# 1. Always preview first (makes zero local changes):
ogr sync --dry-run

# 2. Pull updated databases into ./data:
ogr sync

# Optional: override the remote configured in .env:
ogr sync --remote myremote:ogr-data --dry-run
```

> **Note:** `ogr sync` only **pulls** from remote to local (`rclone sync <RCLONE_REMOTE> <OGR_DATA_DIR>`). To **push** newly indexed data from your on-grid workstation up to your remote storage, run:
> ```bash
> rclone sync ./data remote:ogr-data
> ```

---

### 5. Check System Health: `ogr stats`

Prints a clean status table showing:
- Indexed document count & FTS5 chunk count
- `fts.db` path and size
- LightRAG store status (`initialized` / `not initialized`) and disk size
- Total `data/` directory size
- Configured `EMBED_MODEL`, `QUERY_LLM_MODEL`, `OLLAMA_HOST`, and whether Ollama is currently `reachable` or `unreachable (offline)`

```bash
ogr stats
```

**Offline Ingest Audit (`python -m ingest.audit`):** Run a 100% offline, read-only quality and parity check across your normalized Markdown sources, SQLite FTS5 index, and LightRAG stores (including `agent_ingest` state, 768-dim embedding dimensions, graph hygiene, and stratified chunk samples):

```bash
python -m ingest.audit
python -m ingest.audit --sample 12 --doc-id <doc_id> --json --output audit.json --fail-on-error
```

Coding agents can also use the `review-ingest` skill (`.agents/skills/review-ingest/SKILL.md`) to audit corpus quality before running `ogr sync`.

---

## Configuration Reference (`.env`)

All settings live in `.env` (or standard environment variables, which override `.env`).

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `OGR_DATA_DIR` | `./data` | Where normalized files, `fts.db`, and `lightrag_store/` are stored. |
| `OGR_INBOX_DIR` | `./inbox` | Dropzone folder where you place raw files to ingest. |
| `OLLAMA_HOST` | `http://localhost:11434` | Local Ollama server address. |
| `EMBED_MODEL` | `nomic-embed-text` | Local embedding model (**must match** between ingestion and querying). |
| `QUERY_LLM_MODEL` | `qwen3:8b` | Local Ollama model used to answer questions offline. |
| `OLLAMA_NUM_CTX` | `16384` | Context window size passed to Ollama (tuned for 16 GB RAM laptops). |
| `OLLAMA_TEMP` | `0.1` | Low temperature for factual, faithful answers with minimal creativity. |
| `OLLAMA_KEEP_ALIVE` | `5m` | How long Ollama keeps the model in RAM (`0` unloads immediately to save battery/RAM). |
| `INGEST_LLM_BASE_URL` | `https://api.deepseek.com/v1` | OpenAI-compatible API base URL used **only** during on-grid ingestion. |
| `INGEST_LLM_API_KEY` | *(empty)* | API key for the on-grid ingestion LLM (never used by off-grid `ogr` commands). |
| `INGEST_LLM_MODEL` | `deepseek-chat` | Cloud model name for knowledge-graph entity/relationship extraction. |
| `RCLONE_REMOTE` | `remote:ogr-data` | Default `rclone` remote used by `ogr sync`. |

---

## How Data Is Stored

Everything `ogr` builds lives inside `data/` (which is excluded from git via `.gitignore`):

- `data/sources/` — Clean UTF-8 Markdown copies of your documents with a metadata header (`source_file`, `doc_id`, `ingested_at`, `category`).
- `data/fts.db` — SQLite FTS5 database tracking ingested file SHA-256 hashes and chunked text (`~1,200` characters per chunk with `~150`-character overlap, split on `##` / `###` headers first).
- `data/lightrag_store/` — LightRAG's file-based knowledge graph (GraphML), vector index (NanoVectorDB), and key-value JSON stores.
- `data/ingest.log` — Persistent per-file ingestion log recording successes, skips, warnings, and failed items needing a re-run.
- `data/agent_ingest/` — Staging files and `state.json` created only when using agent-harness indexing (`ingest.agent_ingest`).

---

## Troubleshooting

- **`ogr: command not found`**
  Make sure your virtual environment is active (`source .venv/bin/activate` on macOS/Linux, or `.venv\Scripts\Activate.ps1` on Windows), or run `.venv/bin/ogr` directly.
- **`Ollama unreachable` or model not found**
  Start the Ollama app or run `ollama serve` in a separate terminal, then verify your models are installed with `ollama pull nomic-embed-text` and `ollama pull qwen3:8b`.
- **`INGEST_LLM_API_KEY is missing or still set to a placeholder`**
  Add your real API key to `.env` for full LightRAG ingestion, or run `python -m ingest.run_ingest --fts-only` if you only want local keyword search.
- **`LightRAG store not initialized`**
  You either ran `--fts-only` or haven't ingested/synced yet. Run `python -m ingest.run_ingest` (with an API key) or pull a pre-built store with `ogr sync`.
- **Some documents failed during LightRAG ingestion**
  Check `data/ingest.log` for the per-file error details, then re-run `python -m ingest.run_ingest`—failed LightRAG documents are automatically cleared and retried. You can also run `python -m ingest.audit` offline to verify FTS5 and LightRAG store parity.
- **AI answers feel slow or laptop RAM is tight**
  In `.env`, set `OLLAMA_KEEP_ALIVE=0` so Ollama frees RAM immediately after each answer, or lower `OLLAMA_NUM_CTX` (for example, `8192`). For instant lookups without waiting on an AI model, use `ogr search`.
- **`rclone` not found when running `ogr sync`**
  Install `rclone` from [rclone.org](https://rclone.org/downloads/) and set up your remote once with `rclone config`.

---

## Project Layout & Developer Notes

```text
ogr/
├── .env.example          # Template environment configuration
├── pyproject.toml        # Package metadata, dependencies, and `ogr` CLI entrypoint
├── ingest/               # On-grid ingestion pipeline (parser, FTS5, LightRAG, batch runner, agent ingest, offline audit)
├── ogr/                  # Off-grid CLI & query runtime (config, fts, embeddings, rag, prompts, chat, sync, cli)
├── tests/                # 100% offline pytest suite (100 tests, no live API keys or Ollama required)
└── docs/specs/           # Spec-Driven Development (SDD) specs, tasks, proofs, and validations
```

### Optional Extras & Running Tests

Install development/test tools or optional `docling` support for complex document layouts:

```bash
pip install -e ".[dev]"      # Adds pytest
pip install -e ".[docling]"  # Optional heavy PDF/document parser
```

Run the full offline test suite:

```bash
pytest -v
```

For the original architecture and design specification, see [off-grid-rag.md](off-grid-rag.md).

## License

This project is licensed under the GNU General Public License v3.0 — see [LICENSE](LICENSE) for details.
