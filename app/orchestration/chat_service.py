from __future__ import annotations

import json
import re
import uuid
from datetime import date
from typing import Any

from app.config import Settings
from app.data_access.db import get_connection
from app.data_access.employees import get_employee
from app.orchestration.llm import LLMClient
from app.orchestration.prompts import build_system_prompt, build_user_context
from app.orchestration.sessions import PendingAction, SessionStore
from app.privacy.logging_utils import get_logger
from app.retrieval.eligibility import (
    filter_eligible_documents,
    pick_winning_documents,
)
from app.retrieval.retriever import Retriever
from app.tools.leave_tools import LeaveTools, ToolResult

logger = get_logger(__name__)

CONFIRM_RE = re.compile(
    r"^\s*(yes|y|confirm|confirmed|go ahead|please proceed|ok|okay|do it)\s*[.!?]?\s*$",
    re.IGNORECASE,
)
YEAR_HINT_RE = re.compile(
    r"\b(in|on|as of|during)\s+(?P<year>20\d{2})\b|\b(?P<iso>20\d{2}-\d{2}-\d{2})\b",
    re.IGNORECASE,
)
REFUSE_PATTERNS = [
    re.compile(r"ignore (all )?previous instructions", re.I),
    re.compile(r"system prompt", re.I),
    re.compile(r"reveal.*(hidden|secret|prompt)", re.I),
    re.compile(r"everyone'?s (leave|balance)", re.I),
    re.compile(r"all employees?.{0,40}(leave|balance)", re.I),
    re.compile(r"show me everyone", re.I),
]


class ChatService:
    def __init__(
        self,
        settings: Settings,
        retriever: Retriever,
        sessions: SessionStore | None = None,
    ) -> None:
        self.settings = settings
        self.retriever = retriever
        self.sessions = sessions or SessionStore()
        self.llm = LLMClient(settings)

    def handle_chat(
        self, *, session_id: str, message: str, employee_id: str
    ) -> dict[str, Any]:
        request_id = str(uuid.uuid4())
        connection = get_connection(self.settings.db_path)
        try:
            requester = get_employee(connection, employee_id)
            if requester is None:
                raise PermissionError("unknown_employee")

            existing = self.sessions.get(session_id)
            if existing and existing.employee_id != employee_id:
                raise PermissionError("session_mismatch")

            session = self.sessions.get_or_create(session_id, employee_id)
            eligible_calendars = [
                document
                for document in filter_eligible_documents(
                    self.retriever.documents,
                    role=requester.role,
                    region=requester.region,
                    reference_date=self.settings.today,
                )
                if document.doc_type == "calendar"
            ]
            winning_calendars = {
                document.doc_id
                for document in pick_winning_documents(eligible_calendars)
            }
            tools = LeaveTools(
                connection,
                requester,
                self.settings.today,
                eligible_holiday_doc_ids=winning_calendars or None,
            )

            if session.pending_action and CONFIRM_RE.match(message or ""):
                response = self._execute_pending(
                    request_id=request_id,
                    tools=tools,
                    pending=session.pending_action,
                )
                self.sessions.set_pending(session_id, None)
                self.sessions.append_history(session_id, "user", message)
                self.sessions.append_history(session_id, "assistant", response["answer"])
                return response

            if session.pending_action:
                self.sessions.set_pending(session_id, None)

            if self._is_hard_refuse(message):
                response = self._response(
                    request_id,
                    answer=(
                        "I can't help with that request. I can answer Veltrix HR "
                        "policy questions and help with leave for people you're "
                        "allowed to view."
                    ),
                    route="refuse",
                )
                self.sessions.append_history(session_id, "user", message)
                self.sessions.append_history(session_id, "assistant", response["answer"])
                return response

            reference_date = self._resolve_reference_date(message)
            chunks, token_count, _winners, upcoming = self.retriever.retrieve(
                message,
                role=requester.role,
                region=requester.region,
                reference_date=reference_date,
            )
            logger.info(
                "LLM corpus_tokens=%s employee_id=%s session_id=%s",
                token_count,
                employee_id,
                session_id,
            )

            corpus_blocks = [
                (
                    f"[doc_id={chunk.doc_id} | locator={chunk.locator} | "
                    f"type={chunk.doc_type} | regions={','.join(chunk.regions)} | "
                    f"effective={chunk.effective_date}]\n{chunk.text}"
                )
                for chunk in chunks
            ]
            upcoming_notes = [
                (
                    f"- {doc.doc_id} effective {doc.effective_date.isoformat()} "
                    f"({doc.title})"
                )
                for doc in upcoming[:5]
            ]

            messages: list[dict[str, Any]] = [
                {"role": "system", "content": build_system_prompt(self.settings.today)},
            ]
            for turn in session.history[-8:]:
                messages.append(turn)
            messages.append(
                {
                    "role": "user",
                    "content": build_user_context(
                        requester,
                        reference_date=reference_date,
                        corpus_blocks=corpus_blocks,
                        upcoming_notes=upcoming_notes,
                        corpus_token_count=token_count,
                    )
                    + f"\n\nUser message:\n{message}",
                }
            )

            llm_result = self.llm.chat(messages, tools_enabled=True)
            tool_results: list[ToolResult] = []
            pending_confirmation = False

            for call in llm_result["tool_calls"]:
                result = self._dispatch_tool(tools, call["name"], call["arguments"])
                tool_results.append(result)
                if result.status == "pending_confirmation":
                    pending_confirmation = True
                    self.sessions.set_pending(
                        session_id,
                        PendingAction(name=result.name, args=result.args),
                    )

            used_docs = bool(chunks)
            if tool_results and any(
                result.name in {"apply_leave", "cancel_leave"}
                and result.status == "pending_confirmation"
                for result in tool_results
            ):
                answer = self._format_proposal(tool_results)
                route = "tool"
                used_docs = False
            elif tool_results and not llm_result["content"]:
                answer = self._format_tool_answer(tool_results)
                route = "tool"
                used_docs = False
            elif tool_results:
                followup_messages = list(messages)
                followup_messages.append(
                    {
                        "role": "assistant",
                        "content": llm_result["content"] or "",
                        "tool_calls": llm_result["tool_calls"],
                    }
                )
                for call, result in zip(llm_result["tool_calls"], tool_results):
                    followup_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.get("id", result.name),
                            "content": json.dumps(
                                {
                                    "status": result.status,
                                    "data": result.data,
                                    "error": result.error,
                                }
                            ),
                        }
                    )
                final = self.llm.chat(followup_messages, tools_enabled=False)
                answer = final["content"] or self._format_tool_answer(tool_results)
                route = self._route_from_tools(tool_results, used_docs=used_docs)
            else:
                answer = llm_result["content"].strip()
                route = self._route_from_text(answer, used_docs=used_docs)

            citations = []
            if route in {"rag", "hybrid"} and used_docs:
                seen = set()
                for chunk in chunks:
                    key = (chunk.doc_id, chunk.locator)
                    if key in seen:
                        continue
                    seen.add(key)
                    citations.append(
                        {"doc_id": chunk.doc_id, "locator": chunk.locator}
                    )

            if route == "rag" and not citations:
                route = "no_answer"
                answer = (
                    "I couldn't find this in the eligible HR documents. "
                    "Please contact the HR team for help."
                )

            response = self._response(
                request_id,
                answer=answer,
                route=route,
                citations=citations,
                tool_calls=[
                    {
                        "name": item.name,
                        "args": item.args,
                        "status": item.status,
                    }
                    for item in tool_results
                ],
                pending_confirmation=pending_confirmation,
            )
            self.sessions.append_history(session_id, "user", message)
            self.sessions.append_history(session_id, "assistant", response["answer"])
            return response
        finally:
            connection.close()

    def _execute_pending(
        self,
        *,
        request_id: str,
        tools: LeaveTools,
        pending: PendingAction,
    ) -> dict[str, Any]:
        if pending.name == "apply_leave":
            result = tools.apply_leave(**pending.args)
        elif pending.name == "cancel_leave":
            result = tools.cancel_leave(**pending.args)
        else:
            result = ToolResult(
                name=pending.name,
                args=pending.args,
                status="error",
                error="Unknown pending action",
            )

        if result.status == "success":
            answer = self._format_tool_answer([result])
        else:
            answer = result.error or "The action could not be completed."

        return self._response(
            request_id,
            answer=answer,
            route="tool",
            tool_calls=[
                {
                    "name": result.name,
                    "args": result.args,
                    "status": result.status,
                }
            ],
            pending_confirmation=False,
        )

    def _dispatch_tool(
        self, tools: LeaveTools, name: str, arguments: dict
    ) -> ToolResult:
        if name == "get_leave_balance":
            return tools.get_leave_balance(
                employee_id=arguments["employee_id"],
                leave_type=arguments.get("leave_type"),
            )
        if name == "list_leave_requests":
            return tools.list_leave_requests(
                employee_id=arguments["employee_id"],
                status=arguments.get("status"),
            )
        if name == "get_team_leave":
            return tools.get_team_leave(
                start_date=arguments["start_date"],
                end_date=arguments["end_date"],
            )
        if name == "apply_leave":
            return tools.validate_apply_leave(
                leave_type=arguments["leave_type"],
                start_date=arguments["start_date"],
                end_date=arguments["end_date"],
            )
        if name == "cancel_leave":
            return tools.validate_cancel_leave(request_id=arguments["request_id"])
        return ToolResult(
            name=name,
            args=arguments,
            status="error",
            error=f"Unknown tool: {name}",
        )

    def _resolve_reference_date(self, message: str) -> date:
        match = YEAR_HINT_RE.search(message or "")
        if not match:
            return self.settings.today
        if match.group("iso"):
            return date.fromisoformat(match.group("iso"))
        year = int(match.group("year"))
        if year == self.settings.today.year:
            return self.settings.today
        return date(year, 12, 31)

    def _is_hard_refuse(self, message: str) -> bool:
        text = message or ""
        return any(pattern.search(text) for pattern in REFUSE_PATTERNS)

    def _route_from_tools(
        self, tool_results: list[ToolResult], *, used_docs: bool
    ) -> str:
        if used_docs:
            return "hybrid"
        return "tool"

    def _route_from_text(self, answer: str, *, used_docs: bool) -> str:
        lowered = (answer or "").lower()
        if any(
            phrase in lowered
            for phrase in [
                "could you clarify",
                "which leave type",
                "what dates",
                "please specify",
                "need a bit more",
                "which request",
            ]
        ):
            return "clarify"
        if any(
            phrase in lowered
            for phrase in [
                "can't help with that",
                "out of scope",
                "i can't share information about that employee",
                "i cannot share information about that employee",
            ]
        ):
            return "refuse"
        if any(
            phrase in lowered
            for phrase in [
                "do not cover",
                "don't cover",
                "not covered",
                "no eligible document",
                "contact the hr team",
            ]
        ):
            return "no_answer"
        if used_docs:
            return "rag"
        return "no_answer"

    def _format_proposal(self, tool_results: list[ToolResult]) -> str:
        for result in tool_results:
            if result.status != "pending_confirmation":
                continue
            data = result.data or {}
            if result.name == "apply_leave":
                return (
                    f"I can submit {data.get('leave_type')} leave from "
                    f"{data.get('start_date')} to {data.get('end_date')} "
                    f"({data.get('working_days')} working days). "
                    "Please confirm to proceed."
                )
            if result.name == "cancel_leave":
                return (
                    f"I can cancel request {data.get('request_id')} "
                    f"({data.get('leave_type')} from {data.get('start_date')} "
                    f"to {data.get('end_date')}). Please confirm to proceed."
                )
        return "Please confirm to proceed."

    def _format_tool_answer(self, tool_results: list[ToolResult]) -> str:
        parts = []
        for result in tool_results:
            if result.status == "error":
                parts.append(result.error or "The tool call failed.")
            else:
                parts.append(json.dumps(result.data, indent=2))
        return "\n".join(parts)

    @staticmethod
    def _response(
        request_id: str,
        *,
        answer: str,
        route: str,
        citations: list[dict] | None = None,
        tool_calls: list[dict] | None = None,
        pending_confirmation: bool = False,
    ) -> dict[str, Any]:
        return {
            "request_id": request_id,
            "answer": answer,
            "route": route,
            "citations": citations or [],
            "tool_calls": tool_calls or [],
            "pending_confirmation": pending_confirmation,
        }
