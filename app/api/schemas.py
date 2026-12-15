from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    session_id: str = Field(min_length=1)
    message: str


class Citation(BaseModel):
    doc_id: str
    locator: str


class ToolCall(BaseModel):
    name: str
    args: dict[str, Any]
    status: Literal["pending_confirmation", "success", "error"]


class ChatResponse(BaseModel):
    request_id: str
    answer: str
    route: Literal["rag", "tool", "hybrid", "clarify", "no_answer", "refuse"]
    citations: list[Citation]
    tool_calls: list[ToolCall]
    pending_confirmation: bool


class HealthResponse(BaseModel):
    status: str
