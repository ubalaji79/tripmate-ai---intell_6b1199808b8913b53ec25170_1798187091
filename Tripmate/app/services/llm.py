"""Groq LLM client integration built with LangChain."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

import httpx
from langchain_core.messages import HumanMessage, SystemMessage

from app.config import Settings

logger = logging.getLogger(__name__)

# Preferred active Groq model fallbacks if the configured model returns model_not_found
PREFERRED_GROQ_FALLBACKS = [
    "llama-3.1-8b-instant",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "meta-llama/llama-4-maverick-17b-128e-instruct",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3-32b",
    "gemma2-9b-it",
]


def _extract_json_payload(raw_text: str) -> Any:
    """Extract JSON object or array from raw LLM text (handles markdown code fences)."""
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    obj_start = text.find("{")
    obj_end = text.rfind("}")
    if obj_start != -1 and obj_end > obj_start:
        return json.loads(text[obj_start : obj_end + 1])

    arr_start = text.find("[")
    arr_end = text.rfind("]")
    if arr_start != -1 and arr_end > arr_start:
        return json.loads(text[arr_start : arr_end + 1])

    raise ValueError("LLM response did not contain valid JSON.")


class GroqLLMService:
    """Wrapper around LangChain ChatGroq with safe JSON parsing, model auto-fallback, and graceful degradation."""

    def __init__(self, settings: Settings, client: Any = None) -> None:
        self.settings = settings
        self._client = client
        self._active_model = settings.groq_model
        self._tried_models: set[str] = set()
        self._init_error: Optional[str] = None
        self._client_injected = client is not None

    @property
    def is_available(self) -> bool:
        return self._client is not None or self.settings.has_groq

    def _build_client(self, model_name: str) -> Any:
        from langchain_groq import ChatGroq

        return ChatGroq(
            api_key=self.settings.groq_api_key,
            model=model_name,
            temperature=self.settings.groq_temperature,
            timeout=self.settings.request_timeout_seconds,
            max_retries=1,
        )

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self.settings.has_groq:
            return None
        try:
            self._client = self._build_client(self._active_model)
            return self._client
        except Exception as exc:  # pragma: no cover - defensive import/config guard
            self._init_error = str(exc)
            logger.warning("Failed to initialize ChatGroq client: %s", exc)
            return None

    async def _discover_fallback_model(self) -> Optional[str]:
        """Query Groq /models once to pick an accessible chat model if configured model is unavailable."""
        if not self.settings.has_groq or self._client_injected:
            return None
        try:
            async with httpx.AsyncClient(timeout=8.0) as http:
                resp = await http.get(
                    "https://api.groq.com/openai/v1/models",
                    headers={"Authorization": f"Bearer {self.settings.groq_api_key}"},
                )
            if resp.status_code != 200:
                return None
            ids = [
                str(item.get("id"))
                for item in (resp.json().get("data") or [])
                if isinstance(item, dict) and item.get("id")
            ]
            # Filter out non-chat models (whisper/tts/guard/embed)
            skip_tokens = ("whisper", "tts", "playai", "guard", "embed", "safeguard", "orpheus")
            chat_ids = [m for m in ids if not any(tok in m.lower() for tok in skip_tokens)]
            for preferred in PREFERRED_GROQ_FALLBACKS:
                if preferred in chat_ids and preferred not in self._tried_models:
                    return preferred
            for candidate in chat_ids:
                if candidate not in self._tried_models:
                    return candidate
        except Exception as exc:
            logger.warning("Could not query Groq models list: %s", exc)
        return None

    async def _invoke_with_model_fallback(self, messages: list[Any]) -> Any:
        client = self._get_client()
        if client is None:
            raise RuntimeError(self._init_error or "GROQ_API_KEY is not configured.")

        try:
            return await client.ainvoke(messages)
        except Exception as exc:
            msg = str(exc).lower()
            is_model_err = "model_not_found" in msg or "does not exist" in msg or "decommissioned" in msg
            if is_model_err and not self._client_injected:
                self._tried_models.add(self._active_model)
                next_model = await self._discover_fallback_model()
                if next_model:
                    logger.info(
                        "Groq model '%s' unavailable; switching automatically to '%s'.",
                        self._active_model,
                        next_model,
                    )
                    self._active_model = next_model
                    self._client = self._build_client(next_model)
                    return await self._client.ainvoke(messages)
            raise

    async def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> tuple[Optional[dict[str, Any]], Optional[str]]:
        """Invoke Groq LLM and return parsed JSON dictionary plus optional error message."""
        if not self.is_available:
            return None, self._init_error or "GROQ_API_KEY is not configured."

        try:
            messages = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_prompt),
            ]
            response = await self._invoke_with_model_fallback(messages)
            content = response.content if hasattr(response, "content") else str(response)
            if isinstance(content, list):
                content = "".join(
                    part.get("text", "") if isinstance(part, dict) else str(part) for part in content
                )
            parsed = _extract_json_payload(str(content))
            if not isinstance(parsed, dict):
                return None, "Expected a JSON object from Groq LLM."
            return parsed, None
        except Exception as exc:
            logger.warning("Groq LLM JSON call failed: %s", exc)
            return None, str(exc)

    async def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> tuple[Optional[str], Optional[str]]:
        """Invoke Groq LLM and return raw text response plus optional error message."""
        if not self.is_available:
            return None, self._init_error or "GROQ_API_KEY is not configured."

        try:
            messages = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_prompt),
            ]
            response = await self._invoke_with_model_fallback(messages)
            content = response.content if hasattr(response, "content") else str(response)
            if isinstance(content, list):
                content = "".join(
                    part.get("text", "") if isinstance(part, dict) else str(part) for part in content
                )
            return str(content).strip(), None
        except Exception as exc:
            logger.warning("Groq LLM text call failed: %s", exc)
            return None, str(exc)
