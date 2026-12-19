"""On-grid LightRAG indexer using OpenAI-compatible cloud extraction and local Ollama embeddings."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass
import inspect
import logging
from pathlib import Path
import re
from typing import Any

from lightrag import LightRAG
import openai

try:
    from lightrag.kg.shared_storage import initialize_pipeline_status
except ImportError:  # pragma: no cover - optional in older lightrag releases
    initialize_pipeline_status = None  # type: ignore[assignment]

from ogr.config import Settings, load_settings
from ogr.embeddings import build_local_embedding_func

logger = logging.getLogger(__name__)

DEFAULT_LLM_MAX_ASYNC = 2
DEFAULT_EMBEDDING_MAX_ASYNC = 2
DEFAULT_MAX_PARALLEL_INSERT = 1
RETRYABLE_DOC_STATUSES: frozenset[str] = frozenset({"failed", "processing"})

_FRONTMATTER_BLOCK_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)
_DOC_ID_LINE_RE = re.compile(r"^doc_id:\s*(.+?)\s*$", re.MULTILINE)
_BEARER_TOKEN_RE = re.compile(r"(?i)(Bearer\s+)\S+")
_API_KEY_PARAM_RE = re.compile(r"(?i)(api_key\s*=\s*)([^\s,;'\"]+)")


@dataclass(frozen=True)
class RagIngestResult:
    """Structured outcome from a LightRAG batch ingestion run."""

    ingested: int
    failed: int
    deleted: int
    errors: tuple[str, ...]


def sanitize_error_message(message: str, secret: str) -> str:
    """Redact API keys and authorization tokens from error strings."""
    cleaned = message
    if secret:
        cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = _BEARER_TOKEN_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = _API_KEY_PARAM_RE.sub(r"\1[REDACTED]", cleaned)
    return cleaned


def extract_doc_id(markdown_text: str, file_path: Path) -> str:
    """Extract deterministic doc_id from YAML frontmatter or filename prefix."""
    fm_match = _FRONTMATTER_BLOCK_RE.match(markdown_text)
    if fm_match:
        id_match = _DOC_ID_LINE_RE.search(fm_match.group(1))
        if id_match:
            raw_id = id_match.group(1).strip().strip("\"'")
            if raw_id:
                return raw_id

    stem = file_path.stem
    if "_" in stem:
        prefix = stem.split("_", 1)[0].strip()
        if prefix:
            return prefix
    return stem


def build_ingest_llm_func(
    settings: Settings,
) -> Callable[..., Coroutine[Any, Any, str]]:
    """Create an async OpenAI-compatible completion callback for LightRAG entity extraction."""

    async def _complete(
        prompt: str,
        system_prompt: str | None = None,
        history_messages: list[dict[str, Any]] | None = None,
        keyword_extraction: bool = False,
        **kwargs: Any,
    ) -> str:
        messages: list[dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        if history_messages:
            messages.extend(history_messages)
        messages.append({"role": "user", "content": prompt})

        client = openai.AsyncOpenAI(
            api_key=settings.ingest_llm_api_key,
            base_url=settings.ingest_llm_base_url,
        )
        try:
            response = await client.chat.completions.create(
                model=settings.ingest_llm_model,
                messages=messages,
            )
            content = response.choices[0].message.content
            return content or ""
        finally:
            close_fn = getattr(client, "close", None)
            if callable(close_fn):
                closed = close_fn()
                if inspect.isawaitable(closed):
                    await closed

    return _complete


def build_ingest_lightrag(settings: Settings) -> LightRAG:
    """Construct a LightRAG instance configured for on-grid extraction and local embeddings."""
    settings.lightrag_store_dir.mkdir(parents=True, exist_ok=True)
    return LightRAG(
        working_dir=str(settings.lightrag_store_dir),
        llm_model_func=build_ingest_llm_func(settings),
        llm_model_name=settings.ingest_llm_model,
        embedding_func=build_local_embedding_func(settings),
        llm_model_max_async=DEFAULT_LLM_MAX_ASYNC,
        embedding_func_max_async=DEFAULT_EMBEDDING_MAX_ASYNC,
        max_parallel_insert=DEFAULT_MAX_PARALLEL_INSERT,
    )


@asynccontextmanager
async def open_ingest_rag(settings: Settings) -> AsyncIterator[LightRAG]:
    """Initialize LightRAG storages for ingestion and finalize cleanly on exit."""
    rag = build_ingest_lightrag(settings)
    await rag.initialize_storages()
    if callable(initialize_pipeline_status):
        await initialize_pipeline_status()
    try:
        yield rag
    finally:
        await rag.finalize_storages()


def _extract_doc_status(record: Any) -> tuple[str | None, str | None]:
    """Extract normalized (status, error_msg) from a LightRAG doc_status record."""
    if record is None:
        return None, None
    raw_status = (
        record.get("status")
        if isinstance(record, dict)
        else getattr(record, "status", None)
    )
    if raw_status is not None and hasattr(raw_status, "value"):
        raw_status = raw_status.value
    status = str(raw_status) if raw_status is not None else None

    raw_error = (
        record.get("error_msg")
        if isinstance(record, dict)
        else getattr(record, "error_msg", None)
    )
    error_msg = (
        raw_error.strip() if isinstance(raw_error, str) and raw_error.strip() else None
    )
    return status, error_msg


async def ingest_documents(
    paths: list[Path],
    settings: Settings | None = None,
    superseded_doc_ids: list[str] | None = None,
) -> RagIngestResult:
    """Ingest normalized Markdown files into LightRAG with superseded cleanup and fault isolation."""
    cfg = settings if settings is not None else load_settings()
    to_delete = [doc_id for doc_id in (superseded_doc_ids or []) if doc_id]

    if not paths and not to_delete:
        return RagIngestResult(ingested=0, failed=0, deleted=0, errors=())

    ingested = 0
    failed = 0
    deleted = 0
    errors: list[str] = []

    async with open_ingest_rag(cfg) as rag:
        for old_id in to_delete:
            try:
                await rag.adelete_by_doc_id(old_id)
                deleted += 1
                logger.info("LightRAG deleted superseded doc_id %s", old_id)
            except Exception as exc:
                safe_err = sanitize_error_message(str(exc), cfg.ingest_llm_api_key)
                msg = f"Failed to delete superseded doc_id {old_id} (re-run required): {safe_err}"
                logger.error(msg)
                errors.append(msg)

        for file_path in paths:
            try:
                content = file_path.read_text(encoding="utf-8")
                doc_id = extract_doc_id(content, file_path)
                doc_status = getattr(rag, "doc_status", None)
                if doc_status is not None:
                    existing = await doc_status.get_by_id(doc_id)
                    existing_status, _ = _extract_doc_status(existing)
                    if existing_status in RETRYABLE_DOC_STATUSES:
                        delete_result = await rag.adelete_by_doc_id(doc_id)
                        delete_status = getattr(delete_result, "status", None)
                        if delete_status is not None and delete_status != "success":
                            raise RuntimeError(
                                f"Could not clear {existing_status} LightRAG document {doc_id}: "
                                f"{getattr(delete_result, 'message', delete_status)}"
                            )
                        logger.info(
                            "Cleared %s LightRAG document %s before retry",
                            existing_status,
                            doc_id,
                        )
                await rag.ainsert(content, ids=[doc_id])
                if doc_status is not None:
                    post_record = await doc_status.get_by_id(doc_id)
                    post_status, post_error = _extract_doc_status(post_record)
                    if post_status is not None and post_status != "processed":
                        detail = post_error or f"LightRAG doc_status={post_status!r}"
                        raise RuntimeError(
                            f"LightRAG processing ended with status={post_status!r}: {detail}"
                        )
                ingested += 1
                logger.info("LightRAG ingested %s (doc_id=%s)", file_path.name, doc_id)
            except Exception as exc:
                failed += 1
                safe_err = sanitize_error_message(str(exc), cfg.ingest_llm_api_key)
                msg = f"Failed to ingest {file_path.name} into LightRAG (re-run required): {safe_err}"
                logger.error(msg)
                errors.append(msg)

    logger.info(
        "LightRAG batch complete: ingested=%d failed=%d deleted=%d",
        ingested,
        failed,
        deleted,
    )
    return RagIngestResult(
        ingested=ingested,
        failed=failed,
        deleted=deleted,
        errors=tuple(errors),
    )
