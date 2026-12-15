from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock


@dataclass
class PendingAction:
    name: str
    args: dict


@dataclass
class SessionState:
    employee_id: str
    history: list[dict] = field(default_factory=list)
    pending_action: PendingAction | None = None


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, SessionState] = {}
        self._lock = Lock()

    def get(self, session_id: str) -> SessionState | None:
        with self._lock:
            return self._sessions.get(session_id)

    def get_or_create(self, session_id: str, employee_id: str) -> SessionState:
        with self._lock:
            existing = self._sessions.get(session_id)
            if existing is None:
                state = SessionState(employee_id=employee_id)
                self._sessions[session_id] = state
                return state
            return existing

    def set_pending(
        self, session_id: str, pending: PendingAction | None
    ) -> None:
        with self._lock:
            session = self._sessions[session_id]
            session.pending_action = pending

    def append_history(self, session_id: str, role: str, content: str) -> None:
        with self._lock:
            self._sessions[session_id].history.append(
                {"role": role, "content": content}
            )
            self._sessions[session_id].history = self._sessions[session_id].history[
                -12:
            ]