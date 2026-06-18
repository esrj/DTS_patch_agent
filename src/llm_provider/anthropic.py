from __future__ import annotations

import os
import json

from .base import LLMProvider, LLMResponse, Message, Role, LLMError


class AnthropicProvider(LLMProvider):
    """Anthropic Claude provider using the official anthropic SDK."""

    DEFAULT_MODEL = "claude-sonnet-4-5"

    def __init__(self, api_key: str | None = None, model: str | None = None):
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY", "")
        self.model_name = (
            model
            or os.getenv("ANTHROPIC_MODEL")
            or os.getenv("DEFAULT_LLM_MODEL")
            or self.DEFAULT_MODEL
        )
        self._client = None

    @property
    def name(self) -> str:
        return "anthropic"

    def is_available(self) -> bool:
        if not self.api_key:
            return False
        try:
            import anthropic  # noqa: F401
            return True
        except ImportError:
            return False

    def _get_client(self):
        if self._client is not None:
            return self._client

        if not self.api_key:
            raise LLMError("ANTHROPIC_API_KEY is not set.")

        try:
            from anthropic import Anthropic
        except ImportError as exc:
            raise LLMError(
                "anthropic is not installed. Install it with: pip install anthropic"
            ) from exc

        self._client = Anthropic(api_key=self.api_key)
        return self._client

    def _split_messages(self, messages: list[Message]) -> tuple[str | None, list[dict]]:
        """
        Anthropic has a separate system parameter.
        User / assistant messages go into messages=[].
        """
        system_parts: list[str] = []
        chat_messages: list[dict] = []

        for msg in messages:
            if msg.role == Role.SYSTEM:
                system_parts.append(msg.content)
            elif msg.role == Role.USER:
                chat_messages.append({"role": "user", "content": msg.content})
            elif msg.role == Role.ASSISTANT:
                chat_messages.append({"role": "assistant", "content": msg.content})

        system_prompt = "\n\n".join(system_parts).strip() or None

        if not chat_messages:
            chat_messages.append({"role": "user", "content": system_prompt or ""})

        return system_prompt, chat_messages

    def complete(
        self,
        messages: list[Message],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 8192,
        json_mode: bool = False,
    ) -> LLMResponse:
        client = self._get_client()
        selected_model = model or self.model_name

        system_prompt, chat_messages = self._split_messages(messages)

        if json_mode:
            json_instruction = (
                "Return only valid JSON. Do not include markdown fences or explanation."
            )
            if system_prompt:
                system_prompt = f"{system_prompt}\n\n{json_instruction}"
            else:
                system_prompt = json_instruction

        try:
            kwargs = {
                "model": selected_model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "messages": chat_messages,
            }

            if system_prompt:
                kwargs["system"] = system_prompt

            response = client.messages.create(**kwargs)

        except Exception as exc:
            raise LLMError(f"Anthropic API call failed: {exc}") from exc

        text = self._extract_text(response)

        if not text:
            raise LLMError("Anthropic returned empty text.")

        if json_mode:
            text = self._normalize_json_text(text)

        usage = self._extract_usage(response)

        return LLMResponse(
            content=text,
            provider=self.name,
            model=selected_model,
            usage=usage,
        )

    def _extract_text(self, response) -> str:
        parts: list[str] = []

        for block in getattr(response, "content", []) or []:
            if getattr(block, "type", None) == "text":
                parts.append(getattr(block, "text", "") or "")

        return "".join(parts).strip()

    def _normalize_json_text(self, text: str) -> str:
        try:
            parsed = json.loads(text)
            return json.dumps(parsed, ensure_ascii=False, indent=2)
        except Exception:
            return text

    def _extract_usage(self, response) -> dict[str, int]:
        usage_obj = getattr(response, "usage", None)
        if not usage_obj:
            return {}

        input_tokens = getattr(usage_obj, "input_tokens", 0) or 0
        output_tokens = getattr(usage_obj, "output_tokens", 0) or 0

        return {
            "prompt_tokens": input_tokens,
            "completion_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        }