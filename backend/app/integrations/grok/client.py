"""Centralized xAI Grok LLM service abstraction with tool calling, retries, and token tracking."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from openai import AsyncOpenAI

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


ToolExecutor = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def add(self, prompt: int, completion: int, total: int) -> None:
        self.prompt_tokens += prompt
        self.completion_tokens += completion
        self.total_tokens += total

    def to_dict(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }


@dataclass
class LLMResult:
    content: str
    parsed_json: Optional[dict[str, Any]] = None
    tool_calls_executed: int = 0
    tool_trace: list[dict[str, Any]] = field(default_factory=list)
    token_usage: TokenUsage = field(default_factory=TokenUsage)
    used_fallback: bool = False


def extract_json_object(text: str) -> Optional[dict[str, Any]]:
    """Parse a JSON object from model output, tolerating fenced markdown blocks."""
    if not text:
        return None
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    try:
        obj = json.loads(stripped)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start != -1 and end > start:
            try:
                obj = json.loads(stripped[start : end + 1])
                return obj if isinstance(obj, dict) else None
            except json.JSONDecodeError:
                return None
    return None


class GrokLLMService:
    """Shared Grok API client handling tool loops, retries, timeouts, and token budgets."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        openai_client: Optional[Any] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client = openai_client

    @property
    def is_configured(self) -> bool:
        if self._client is not None:
            return True
        key = (self.settings.xai_api_key or "").strip()
        return bool(key and key != "your_xai_api_key" and key != "your_api_key")

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self.settings.xai_api_key,
                base_url=self.settings.xai_base_url,
                timeout=float(self.settings.grok_timeout),
                max_retries=self.settings.grok_max_retries,
            )
        return self._client

    async def _create_completion(
        self,
        messages: list[dict[str, Any]],
        tools: Optional[list[dict[str, Any]]] = None,
        reasoning_effort: Optional[str] = None,
        max_tokens: int = 2048,
        temperature: float = 0.1,
        response_format_json: bool = False,
    ) -> Any:
        client = self._get_client()
        kwargs: dict[str, Any] = {
            "model": self.settings.grok_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        effort = reasoning_effort or self.settings.grok_reasoning_effort
        if effort and "grok" in self.settings.grok_model.lower() and "mini" in self.settings.grok_model.lower():
            kwargs["reasoning_effort"] = effort
        if response_format_json and not tools:
            kwargs["response_format"] = {"type": "json_object"}

        last_exc: Optional[Exception] = None
        for attempt in range(self.settings.grok_max_retries):
            try:
                return await client.chat.completions.create(**kwargs)
            except TypeError:
                # In case selected model/endpoint doesn't accept reasoning_effort or response_format
                kwargs.pop("reasoning_effort", None)
                kwargs.pop("response_format", None)
                return await client.chat.completions.create(**kwargs)
            except Exception as exc:
                last_exc = exc
                logger.warning("Grok API attempt %d failed: %s", attempt + 1, exc)
                if attempt + 1 < self.settings.grok_max_retries:
                    await asyncio.sleep(min(2**attempt, 5))
        raise RuntimeError(f"Grok API call failed after retries: {last_exc}") from last_exc

    async def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        reasoning_effort: str = "medium",
        max_tokens: int = 2048,
    ) -> LLMResult:
        """Single-turn structured JSON generation."""
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        response = await self._create_completion(
            messages=messages,
            reasoning_effort=reasoning_effort,
            max_tokens=max_tokens,
            response_format_json=True,
        )
        usage = TokenUsage()
        if getattr(response, "usage", None):
            usage.add(
                int(getattr(response.usage, "prompt_tokens", 0) or 0),
                int(getattr(response.usage, "completion_tokens", 0) or 0),
                int(getattr(response.usage, "total_tokens", 0) or 0),
            )
        content = response.choices[0].message.content or ""
        return LLMResult(
            content=content,
            parsed_json=extract_json_object(content),
            token_usage=usage,
        )

    async def run_tool_loop(
        self,
        system_prompt: str,
        user_prompt: str,
        tools_schema: list[dict[str, Any]],
        tool_executor: ToolExecutor,
        reasoning_effort: str = "high",
        max_tool_calls: Optional[int] = None,
        max_tokens_budget: Optional[int] = None,
        on_tool_executed: Optional[Callable[[str, dict[str, Any], bool], Awaitable[None]]] = None,
    ) -> LLMResult:
        """
        Execute an iterative Grok function-calling loop with strict tool validation,
        tool-call caps, and token budgets.
        """
        max_calls = max_tool_calls or self.settings.max_agent_tool_calls
        budget = max_tokens_budget or self.settings.max_agent_tokens
        allowed_tool_names = {t["function"]["name"] for t in tools_schema}

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        usage = TokenUsage()
        tool_trace: list[dict[str, Any]] = []
        calls_executed = 0

        for _ in range(max_calls + 2):
            if usage.total_tokens >= budget:
                logger.info("Agent token budget (%d) reached; forcing synthesis.", budget)
                break

            active_tools = tools_schema if calls_executed < max_calls else None
            response = await self._create_completion(
                messages=messages,
                tools=active_tools,
                reasoning_effort=reasoning_effort,
                max_tokens=2048,
            )
            if getattr(response, "usage", None):
                usage.add(
                    int(getattr(response.usage, "prompt_tokens", 0) or 0),
                    int(getattr(response.usage, "completion_tokens", 0) or 0),
                    int(getattr(response.usage, "total_tokens", 0) or 0),
                )

            msg = response.choices[0].message
            tool_calls = getattr(msg, "tool_calls", None) or []

            if not tool_calls:
                content = msg.content or ""
                return LLMResult(
                    content=content,
                    parsed_json=extract_json_object(content),
                    tool_calls_executed=calls_executed,
                    tool_trace=tool_trace,
                    token_usage=usage,
                )

            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in tool_calls
                ],
            }
            messages.append(assistant_msg)

            for tc in tool_calls:
                name = tc.function.name
                raw_args = tc.function.arguments or "{}"
                if calls_executed >= max_calls:
                    result_payload: dict[str, Any] = {
                        "error": "Tool call limit reached; summarize findings with gathered evidence."
                    }
                    ok = False
                elif name not in allowed_tool_names:
                    result_payload = {"error": f"Unauthorized or unknown tool '{name}'."}
                    ok = False
                else:
                    try:
                        parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                        if not isinstance(parsed_args, dict):
                            raise ValueError("Tool arguments must be a JSON object.")
                        result_payload = await tool_executor(name, parsed_args)
                        ok = "error" not in result_payload
                    except Exception as exc:
                        result_payload = {"error": f"Tool execution error: {exc}"}
                        ok = False
                    calls_executed += 1

                tool_trace.append({"tool": name, "ok": ok})
                if on_tool_executed:
                    await on_tool_executed(name, result_payload, ok)

                serialized = json.dumps(result_payload, default=str)[:12000]
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": serialized,
                    }
                )

        # Final request without tools if loop ended due to budget/cap
        messages.append(
            {
                "role": "user",
                "content": "Tool budget exhausted. Produce your final structured JSON findings now.",
            }
        )
        final_resp = await self._create_completion(
            messages=messages,
            tools=None,
            reasoning_effort="medium",
            max_tokens=1500,
            response_format_json=True,
        )
        if getattr(final_resp, "usage", None):
            usage.add(
                int(getattr(final_resp.usage, "prompt_tokens", 0) or 0),
                int(getattr(final_resp.usage, "completion_tokens", 0) or 0),
                int(getattr(final_resp.usage, "total_tokens", 0) or 0),
            )
        final_text = final_resp.choices[0].message.content or ""
        return LLMResult(
            content=final_text,
            parsed_json=extract_json_object(final_text),
            tool_calls_executed=calls_executed,
            tool_trace=tool_trace,
            token_usage=usage,
        )
