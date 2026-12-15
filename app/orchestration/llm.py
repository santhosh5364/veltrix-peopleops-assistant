from __future__ import annotations

import json
from typing import Any

from app.config import Settings
from app.privacy.logging_utils import get_logger

logger = get_logger(__name__)

TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "get_leave_balance",
            "description": "Get remaining leave balance for one employee.",
            "parameters": {
                "type": "object",
                "properties": {
                    "employee_id": {"type": "string"},
                    "leave_type": {
                        "type": "string",
                        "enum": ["annual", "sick"],
                    },
                },
                "required": ["employee_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_leave_requests",
            "description": "List leave requests for one employee.",
            "parameters": {
                "type": "object",
                "properties": {
                    "employee_id": {"type": "string"},
                    "status": {
                        "type": "string",
                        "enum": ["pending", "approved", "cancelled"],
                    },
                },
                "required": ["employee_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_team_leave",
            "description": "Get pending/approved leave for the requester's direct reports.",
            "parameters": {
                "type": "object",
                "properties": {
                    "start_date": {"type": "string"},
                    "end_date": {"type": "string"},
                },
                "required": ["start_date", "end_date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "apply_leave",
            "description": "Propose or apply leave for the requester only.",
            "parameters": {
                "type": "object",
                "properties": {
                    "leave_type": {
                        "type": "string",
                        "enum": ["annual", "sick"],
                    },
                    "start_date": {"type": "string"},
                    "end_date": {"type": "string"},
                },
                "required": ["leave_type", "start_date", "end_date"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_leave",
            "description": "Propose or cancel one of the requester's leave requests.",
            "parameters": {
                "type": "object",
                "properties": {
                    "request_id": {"type": "string"},
                },
                "required": ["request_id"],
            },
        },
    },
]


class LLMClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.provider = settings.llm_provider.lower()
        self.model = settings.llm_model

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools_enabled: bool = True,
    ) -> dict[str, Any]:
        if self.provider == "openai":
            return self._chat_openai(messages, tools_enabled=tools_enabled)
        if self.provider == "anthropic":
            return self._chat_anthropic(messages, tools_enabled=tools_enabled)
        if self.provider in {"google", "gemini"}:
            return self._chat_google(messages, tools_enabled=tools_enabled)
        raise ValueError(f"Unsupported LLM_PROVIDER: {self.provider}")

    def _chat_openai(
        self, messages: list[dict[str, Any]], *, tools_enabled: bool
    ) -> dict[str, Any]:
        from openai import OpenAI

        client = OpenAI(api_key=self.settings.openai_api_key)
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
        }
        if tools_enabled:
            kwargs["tools"] = TOOL_DEFINITIONS
            kwargs["tool_choice"] = "auto"
        response = client.chat.completions.create(**kwargs)
        message = response.choices[0].message
        tool_calls = []
        if message.tool_calls:
            for call in message.tool_calls:
                tool_calls.append(
                    {
                        "id": call.id,
                        "name": call.function.name,
                        "arguments": json.loads(call.function.arguments or "{}"),
                    }
                )
        return {
            "content": message.content or "",
            "tool_calls": tool_calls,
            "raw": message,
        }

    def _chat_anthropic(
        self, messages: list[dict[str, Any]], *, tools_enabled: bool
    ) -> dict[str, Any]:
        import anthropic

        client = anthropic.Anthropic(api_key=self.settings.anthropic_api_key)
        system = ""
        converted = []
        for message in messages:
            if message["role"] == "system":
                system = message["content"]
                continue
            if message["role"] == "tool":
                converted.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": message.get("tool_call_id", "tool"),
                                "content": message["content"],
                            }
                        ],
                    }
                )
                continue
            converted.append(
                {"role": message["role"], "content": message["content"]}
            )

        tools = []
        if tools_enabled:
            for item in TOOL_DEFINITIONS:
                function = item["function"]
                tools.append(
                    {
                        "name": function["name"],
                        "description": function["description"],
                        "input_schema": function["parameters"],
                    }
                )

        response = client.messages.create(
            model=self.model,
            max_tokens=1200,
            temperature=0,
            system=system,
            messages=converted,
            tools=tools or anthropic.NOT_GIVEN,
        )
        content = ""
        tool_calls = []
        for block in response.content:
            if block.type == "text":
                content += block.text
            elif block.type == "tool_use":
                tool_calls.append(
                    {
                        "id": block.id,
                        "name": block.name,
                        "arguments": block.input,
                    }
                )
        return {"content": content, "tool_calls": tool_calls, "raw": response}

    def _chat_google(
        self, messages: list[dict[str, Any]], *, tools_enabled: bool
    ) -> dict[str, Any]:
        import google.generativeai as genai

        genai.configure(api_key=self.settings.google_api_key)
        system = next(
            (message["content"] for message in messages if message["role"] == "system"),
            "",
        )
        model = genai.GenerativeModel(
            model_name=self.model,
            system_instruction=system,
        )
        history = []
        for message in messages:
            if message["role"] == "system":
                continue
            role = "user" if message["role"] == "user" else "model"
            history.append({"role": role, "parts": [message.get("content", "")]})
        response = model.generate_content(
            history,
            generation_config={"temperature": 0},
        )
        return {
            "content": response.text or "",
            "tool_calls": [],
            "raw": response,
        }
