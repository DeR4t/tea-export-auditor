"""Extract structured fields from export shipping PDFs using the Gemini API."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from pydantic import ValidationError

try:
    import httpcore2
except ImportError:
    httpcore2 = None  # type: ignore[assignment]

try:
    import httpx2
except ImportError:
    httpx2 = None  # type: ignore[assignment]

MODEL = "models/gemini-3.5-flash-lite"
API_CALL_INTERVAL_SECONDS = 4.0
RETRY_DELAYS_SECONDS = (5, 10, 20, 40)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROMPT_PATH = PROJECT_ROOT / "extraction_prompt.txt"
SCHEMA_PATH = PROJECT_ROOT / "extraction_schema.json"
CACHE_DIR = PROJECT_ROOT / "cache"

_last_api_call_at: float | None = None


def _to_lowercase_json_schema(node: Any) -> Any:
    """Convert an OpenAPI-style Gemini schema dict to lowercase JSON Schema."""
    if isinstance(node, list):
        return [_to_lowercase_json_schema(item) for item in node]
    if not isinstance(node, dict):
        return node

    converted: dict[str, Any] = {}
    nullable = bool(node.get("nullable"))
    for key, value in node.items():
        if key == "nullable":
            continue
        if key == "type" and isinstance(value, str):
            lowered = value.lower()
            converted[key] = [lowered, "null"] if nullable else lowered
        else:
            converted[key] = _to_lowercase_json_schema(value)

    if nullable and "type" not in converted:
        converted = {"anyOf": [converted, {"type": "null"}]}
    return converted


def _wait_for_rate_limit() -> None:
    """Wait until at least API_CALL_INTERVAL_SECONDS have elapsed since the last call."""
    if _last_api_call_at is None:
        return
    elapsed = time.monotonic() - _last_api_call_at
    remaining = API_CALL_INTERVAL_SECONDS - elapsed
    if remaining > 0:
        time.sleep(remaining)


def _is_retryable_error(exc: Exception) -> bool:
    """Return True if the error is HTTP 429, HTTP 503, or a timeout."""
    if isinstance(exc, errors.APIError):
        return exc.code in (429, 503)
    timeout_types: list[type[BaseException]] = [TimeoutError]
    if httpx2 is not None:
        timeout_types.append(httpx2.TimeoutException)
    if httpcore2 is not None:
        timeout_types.append(httpcore2.TimeoutException)
    return isinstance(exc, tuple(timeout_types))


def _generate_with_schema(
    client: genai.Client,
    contents: list[Any],
    system_instruction: str,
    schema: dict[str, Any],
) -> types.GenerateContentResponse:
    """Call generate_content with response_schema, falling back to response_json_schema."""
    global _last_api_call_at
    try:
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=schema,
            temperature=0,
        )
        return client.models.generate_content(
            model=MODEL,
            contents=contents,
            config=config,
        )
    except (ValueError, TypeError, ValidationError, errors.ClientError) as exc:
        if isinstance(exc, errors.ClientError):
            _last_api_call_at = time.monotonic()
            if exc.code not in (400, 422):
                raise
            _wait_for_rate_limit()
        json_schema = _to_lowercase_json_schema(schema)
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_json_schema=json_schema,
            temperature=0,
        )
        return client.models.generate_content(
            model=MODEL,
            contents=contents,
            config=config,
        )


def _call_with_retries(
    client: genai.Client,
    contents: list[Any],
    system_instruction: str,
    schema: dict[str, Any],
    doc_name: str,
) -> types.GenerateContentResponse:
    """Call Gemini with rate limiting and exponential backoff on 429/503/timeout."""
    global _last_api_call_at

    total_attempts = len(RETRY_DELAYS_SECONDS) + 1
    for attempt in range(total_attempts):
        _wait_for_rate_limit()
        try:
            try:
                return _generate_with_schema(
                    client=client,
                    contents=contents,
                    system_instruction=system_instruction,
                    schema=schema,
                )
            finally:
                _last_api_call_at = time.monotonic()
        except Exception as exc:
            if not _is_retryable_error(exc):
                if isinstance(exc, errors.APIError):
                    raise RuntimeError(
                        f"Gemini API error (HTTP {exc.code}) for {doc_name}: {exc.message or exc}"
                    ) from exc
                raise RuntimeError(
                    f"Gemini API request failed for {doc_name}: {exc}"
                ) from exc
            if attempt >= len(RETRY_DELAYS_SECONDS):
                raise RuntimeError(
                    f"Gemini API request failed for {doc_name} after "
                    f"{len(RETRY_DELAYS_SECONDS)} retries: {exc}"
                ) from exc
            time.sleep(RETRY_DELAYS_SECONDS[attempt])

    raise RuntimeError(f"Gemini API request failed for {doc_name}")


def extract_document(pdf_path: str | Path) -> dict[str, Any]:
    """Extract structured shipping document fields from a PDF, with disk caching."""
    source_path = Path(pdf_path)
    if not source_path.is_absolute():
        source_path = (Path.cwd() / source_path).resolve()
    if not source_path.exists():
        raise FileNotFoundError(f"Document not found: {source_path}")

    cache_path = CACHE_DIR / f"{source_path.stem}.json"
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    load_dotenv(PROJECT_ROOT / ".env")
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is not set in environment or .env")

    system_instruction = PROMPT_PATH.read_text(encoding="utf-8")
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    pdf_bytes = source_path.read_bytes()

    client = genai.Client(api_key=api_key)
    contents = [
        types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
        "Extract the structured fields from this document.",
    ]

    response = _call_with_retries(
        client=client,
        contents=contents,
        system_instruction=system_instruction,
        schema=schema,
        doc_name=source_path.name,
    )

    if not response.text:
        raise RuntimeError(f"Empty response from Gemini API for {source_path.name}")

    result: dict[str, Any] = json.loads(response.text)

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return result


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "samples/sample_commercial_invoice.pdf"
    extracted = extract_document(target)
    print(json.dumps(extracted, indent=2, ensure_ascii=False))
