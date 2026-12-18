"""100% off-grid LightRAG query engine backed exclusively by local Ollama."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, cast

import httpx
from lightrag import LightRAG, QueryParam
import ollama

try:
    from lightrag.kg.shared_storage import initialize_pipeline_status
except ImportError:  # pragma: no cover - optional in older lightrag releases
    initialize_pipeline_status = None  # type: ignore[assignment]

from ogr.config import Settings, load_settings
from ogr.embeddings import build_local_embedding_func
from ogr.fts import search_fts
from ogr.prompts import build_query_instructions

ProgressCallback = Callable[[str], None]

VALID_QUERY_MODES: tuple[str, ...] = ("local", "global", "hybrid", "naive")
DEFAULT_QUERY_MODE = "hybrid"
QueryMode = Literal["local", "global", "hybrid", "naive"]
MAX_HISTORY_TURN_PAIRS: int = 6
VALID_HISTORY_ROLES: frozenset[str] = frozenset({"user", "assistant"})


class RagError(RuntimeError):
    """Base error for off-grid LightRAG query failures."""


class InvalidQueryModeError(RagError):
    """Raised when an unsupported LightRAG query mode is requested."""


class RagStoreNotInitializedError(RagError):
    """Raised when data/lightrag_store/ has not been populated yet."""


class OllamaConnectionError(RagError):
    """Raised when the local Ollama daemon or model is unreachable."""


def validate_query_mode(mode: str) -> QueryMode:
    """Validate and normalize a LightRAG query mode."""
    normalized = mode.strip().lower()
    if normalized not in VALID_QUERY_MODES:
        supported = ", ".join(VALID_QUERY_MODES)
        raise InvalidQueryModeError(
            f"Invalid query mode {mode!r}. Supported modes: {supported}."
        )
    return cast(QueryMode, normalized)


def normalize_conversation_history(
    history: Sequence[Mapping[str, Any]] | None,
    *,
    max_turn_pairs: int = MAX_HISTORY_TURN_PAIRS,
) -> list[dict[str, str]]:
    """Validate, copy, and bound multi-turn conversation history for LightRAG.

    Each entry must be a mapping with ``role`` in ``{"user", "assistant"}``
    (case-insensitive, stripped) and a ``str`` ``content``; invalid entries raise
    ``ValueError``. Returns a fresh list truncated to at most ``2 * max_turn_pairs``
    most-recent messages (or ``[]`` when ``history`` is ``None``/empty or
    ``max_turn_pairs == 0``).
    """
    if max_turn_pairs < 0:
        raise ValueError("max_turn_pairs must be >= 0.")
    if not history:
        return []

    normalized: list[dict[str, str]] = []
    for idx, entry in enumerate(history):
        if not isinstance(entry, Mapping):
            raise ValueError(
                f"Conversation history entry at index {idx} must be a mapping."
            )
        raw_role = entry.get("role")
        if not isinstance(raw_role, str):
            raise ValueError(
                f"Conversation history entry at index {idx} must have a string role."
            )
        role = raw_role.strip().lower()
        if role not in VALID_HISTORY_ROLES:
            raise ValueError(
                f"Conversation history entry at index {idx} has invalid role {raw_role!r}; "
                "expected 'user' or 'assistant'."
            )
        content = entry.get("content")
        if not isinstance(content, str):
            raise ValueError(
                f"Conversation history entry at index {idx} must have string content."
            )
        normalized.append({"role": role, "content": content})

    if max_turn_pairs == 0:
        return []
    return normalized[-(2 * max_turn_pairs) :]


def is_lightrag_store_initialized(store_dir: Path) -> bool:
    """Return True if store_dir exists and contains at least one non-hidden store file."""
    if not store_dir.is_dir():
        return False
    return any(
        item.is_file() and not item.name.startswith(".")
        for item in store_dir.iterdir()
    )


def _extract_chat_content(response: Any) -> str:
    message = getattr(response, "message", None)
    if message is not None:
        content = getattr(message, "content", None)
        if isinstance(content, str):
            return content
    if isinstance(response, dict):
        msg = response.get("message")
        if isinstance(msg, dict):
            content = msg.get("content")
            if isinstance(content, str):
                return content
    raise ValueError("Ollama chat response did not include message content")


def _format_ollama_error(settings: Settings, exc: Exception) -> str:
    return (
        f"Local Ollama request failed at {settings.ollama_host} "
        f"(model={settings.query_llm_model}): {exc}. "
        f"Ensure Ollama is running (`ollama serve`) and pull the model "
        f"(`ollama pull {settings.query_llm_model}`)."
    )


def _ollama_format_from_response_format(response_format: Any) -> Any:
    """Translate a JSON-schema response_format into Ollama's native format field."""
    if isinstance(response_format, dict):
        fmt_type = response_format.get("type")
        if fmt_type == "json_object":
            return "json"
        if fmt_type == "json_schema":
            schema = response_format.get("json_schema")
            if isinstance(schema, dict):
                return schema.get("schema", schema)
    return response_format


def _disable_thinking_for_model(model: str) -> bool:
    """Return True for local models that must not spend minutes in thinking mode."""
    return model.strip().lower().startswith("qwen3")


def build_query_llm_func(
    settings: Settings,
    progress: ProgressCallback | None = None,
) -> Callable[..., Coroutine[Any, Any, str]]:
    """Build an async local Ollama chat callback forwarding num_ctx, temperature, and keep_alive."""

    async def _complete(
        prompt: str,
        system_prompt: str | None = None,
        history_messages: list[dict[str, Any]] | None = None,
        keyword_extraction: bool = False,
        response_format: Any = None,
        **kwargs: Any,
    ) -> str:
        if progress is not None:
            if keyword_extraction or response_format is not None:
                progress(f"Extracting search keywords with {settings.query_llm_model}...")
            else:
                progress(
                    f"Generating answer with {settings.query_llm_model} on CPU "
                    "(this can take a minute)..."
                )
        messages: list[dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        if history_messages:
            messages.extend(history_messages)
        messages.append({"role": "user", "content": prompt})

        chat_extras: dict[str, Any] = {}
        if response_format is not None:
            chat_extras["format"] = _ollama_format_from_response_format(
                response_format
            )
        if _disable_thinking_for_model(settings.query_llm_model):
            # qwen3 models default to long chain-of-thought reasoning, which
            # makes keyword extraction and answers hang for minutes on CPU.
            chat_extras["think"] = False

        client = ollama.AsyncClient(host=settings.ollama_host)
        try:
            response = await client.chat(
                model=settings.query_llm_model,
                messages=messages,
                options={
                    "num_ctx": settings.ollama_num_ctx,
                    "temperature": settings.ollama_temp,
                },
                keep_alive=settings.ollama_keep_alive,
                **chat_extras,
            )
            return _extract_chat_content(response)
        except (
            httpx.HTTPError,
            ollama.ResponseError,
            ConnectionError,
            TimeoutError,
            OSError,
        ) as exc:
            raise OllamaConnectionError(_format_ollama_error(settings, exc)) from exc

    return _complete


def build_query_lightrag(
    settings: Settings,
    progress: ProgressCallback | None = None,
) -> LightRAG:
    """Construct a local-only LightRAG instance for off-grid querying."""
    return LightRAG(
        working_dir=str(settings.lightrag_store_dir),
        llm_model_func=build_query_llm_func(settings, progress=progress),
        llm_model_name=settings.query_llm_model,
        embedding_func=build_local_embedding_func(settings),
    )


async def aquery_rag(
    question: str,
    *,
    mode: str = DEFAULT_QUERY_MODE,
    with_fts: bool = False,
    conversation_history: Sequence[Mapping[str, str]] | None = None,
    settings: Settings | None = None,
    progress: ProgressCallback | None = None,
) -> str:
    """Execute an off-grid LightRAG query against local Ollama and data/lightrag_store/."""
    if not question.strip():
        raise ValueError("Question must not be blank.")

    normalized_mode = validate_query_mode(mode)
    normalized_history = normalize_conversation_history(conversation_history)
    cfg = settings if settings is not None else load_settings()

    if not is_lightrag_store_initialized(cfg.lightrag_store_dir):
        raise RagStoreNotInitializedError(
            f"LightRAG store is not initialized at {cfg.lightrag_store_dir}. "
            "Run `python -m ingest.run_ingest` on-grid or sync data/lightrag_store/ first."
        )

    if progress is not None:
        progress("Loading store and retrieving context...")

    fts_hits = search_fts(cfg.fts_db_path, question, limit=3) if with_fts else None
    instructions = build_query_instructions(fts_hits)
    query_param = (
        QueryParam(
            mode=normalized_mode,
            user_prompt=instructions,
            conversation_history=normalized_history,
        )
        if normalized_history
        else QueryParam(mode=normalized_mode, user_prompt=instructions)
    )

    rag = (
        build_query_lightrag(cfg, progress=progress)
        if progress is not None
        else build_query_lightrag(cfg)
    )
    await rag.initialize_storages()
    if callable(initialize_pipeline_status):
        await initialize_pipeline_status()
    try:
        raw_result = await rag.aquery(
            question,
            param=query_param,
        )
    except OllamaConnectionError:
        raise
    except (
        httpx.HTTPError,
        ollama.ResponseError,
        ConnectionError,
        TimeoutError,
        OSError,
    ) as exc:
        raise OllamaConnectionError(_format_ollama_error(cfg, exc)) from exc
    finally:
        await rag.finalize_storages()

    if isinstance(raw_result, str):
        return raw_result
    chunks: list[str] = []
    async for part in raw_result:
        chunks.append(part)
    return "".join(chunks)


def query_rag(
    question: str,
    *,
    mode: str = DEFAULT_QUERY_MODE,
    with_fts: bool = False,
    conversation_history: Sequence[Mapping[str, str]] | None = None,
    settings: Settings | None = None,
    progress: ProgressCallback | None = None,
) -> str:
    """Synchronous wrapper around `aquery_rag` for CLI and script callers."""
    return asyncio.run(
        aquery_rag(
            question,
            mode=mode,
            with_fts=with_fts,
            conversation_history=conversation_history,
            settings=settings,
            progress=progress,
        )
    )
