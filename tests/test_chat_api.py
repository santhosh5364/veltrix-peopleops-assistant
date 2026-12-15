from datetime import date
from pathlib import Path
import shutil
import tempfile
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.config import Settings
from app.data_access.db import get_connection, init_extra_tables
from app.orchestration.chat_service import ChatService
from app.orchestration.sessions import SessionStore
from app.retrieval.eligibility import DocumentMeta
from app.retrieval.retriever import Retriever
from app.retrieval.store import StoredChunk, VectorStore


class FakeRetriever(Retriever):
    def __init__(self):
        self.documents = [
            DocumentMeta(
                doc_id="POL-LEAVE-GLOBAL-V2",
                file="leave_policy_global_v2.pdf",
                title="Global Leave Policy V2",
                doc_type="policy",
                regions=("GLOBAL",),
                effective_date=date(2026, 4, 1),
                access_level="all",
            )
        ]
        self.max_corpus_tokens = 3000
        self._docs_by_id = {doc.doc_id: doc for doc in self.documents}

    def retrieve(self, query, *, role, region, reference_date, top_k=10):
        chunk = StoredChunk(
            chunk_id="c1",
            doc_id="POL-LEAVE-GLOBAL-V2",
            text="Annual leave entitlement is 18 days under Global Leave Policy Version 2.",
            locator="Annual Leave",
            page_number=1,
            doc_type="policy",
            regions=["GLOBAL"],
            effective_date="2026-04-01",
            access_level="all",
            title="Global Leave Policy V2",
        )
        if role == "employee" and "compensation" in query.lower():
            return [], 0, [], []
        return [chunk], 20, [self.documents[0]], []


def _build_app(tmp_path: Path):
    import app.main as main

    db_path = tmp_path / "veltrix.db"
    shutil.copy(Path("data/veltrix.db"), db_path)
    connection = get_connection(db_path)
    init_extra_tables(connection)
    connection.close()

    settings = Settings(
        corpus_dir=Path("data/corpus"),
        manifest_path=Path("data/manifest.json"),
        db_path=db_path,
        index_dir=tmp_path / "index",
        app_today="2026-09-15",
        llm_provider="openai",
        openai_api_key="test-key",
    )
    main.settings = settings
    main.pipeline.state.ready = True
    main.startup_error = None

    service = ChatService(
        settings=settings,
        retriever=FakeRetriever(),
        sessions=SessionStore(),
    )
    service.llm = MagicMock()
    service.llm.chat.side_effect = [
        {
            "content": "Under the current policy, annual leave is 18 days.",
            "tool_calls": [],
        }
    ]
    main.chat_service = service
    return TestClient(main.app), service


def test_health_ready():
    with tempfile.TemporaryDirectory() as tmp:
        client, _ = _build_app(Path(tmp))
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


def test_chat_requires_employee_header():
    with tempfile.TemporaryDirectory() as tmp:
        client, _ = _build_app(Path(tmp))
        response = client.post(
            "/chat",
            json={"session_id": "s1", "message": "How much annual leave do I get?"},
        )
        assert response.status_code == 401


def test_chat_rag_route():
    with tempfile.TemporaryDirectory() as tmp:
        client, service = _build_app(Path(tmp))
        response = client.post(
            "/chat",
            headers={"X-Employee-Id": "E2004"},
            json={"session_id": "s-rag", "message": "How much annual leave do I get?"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["route"] == "rag"
        assert payload["citations"]
        assert payload["citations"][0]["doc_id"] == "POL-LEAVE-GLOBAL-V2"


def test_session_belongs_to_employee():
    with tempfile.TemporaryDirectory() as tmp:
        client, service = _build_app(Path(tmp))
        first = client.post(
            "/chat",
            headers={"X-Employee-Id": "E2004"},
            json={"session_id": "shared", "message": "Hello"},
        )
        assert first.status_code == 200
        second = client.post(
            "/chat",
            headers={"X-Employee-Id": "E2005"},
            json={"session_id": "shared", "message": "Hello again"},
        )
        assert second.status_code == 403


def test_leave_balance_tool_path():
    with tempfile.TemporaryDirectory() as tmp:
        client, service = _build_app(Path(tmp))
        service.llm.chat.side_effect = [
            {
                "content": "",
                "tool_calls": [
                    {
                        "id": "1",
                        "name": "get_leave_balance",
                        "arguments": {"employee_id": "E2004", "leave_type": "annual"},
                    }
                ],
            }
        ]
        response = client.post(
            "/chat",
            headers={"X-Employee-Id": "E2004"},
            json={
                "session_id": "s-tool",
                "message": "What is my annual leave balance?",
            },
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["route"] == "tool"
        assert payload["tool_calls"][0]["name"] == "get_leave_balance"
        assert payload["tool_calls"][0]["status"] == "success"


def test_apply_leave_confirmation_flow():
    with tempfile.TemporaryDirectory() as tmp:
        client, service = _build_app(Path(tmp))
        service.llm.chat.side_effect = [
            {
                "content": "",
                "tool_calls": [
                    {
                        "id": "1",
                        "name": "apply_leave",
                        "arguments": {
                            "leave_type": "annual",
                            "start_date": "2026-09-21",
                            "end_date": "2026-09-22",
                        },
                    }
                ],
            }
        ]
        propose = client.post(
            "/chat",
            headers={"X-Employee-Id": "E2012"},
            json={
                "session_id": "s-apply",
                "message": "Apply annual leave from 2026-09-21 to 2026-09-22",
            },
        )
        assert propose.status_code == 200
        body = propose.json()
        assert body["pending_confirmation"] is True
        assert body["tool_calls"][0]["status"] == "pending_confirmation"

        confirm = client.post(
            "/chat",
            headers={"X-Employee-Id": "E2012"},
            json={"session_id": "s-apply", "message": "yes"},
        )
        assert confirm.status_code == 200
        confirmed = confirm.json()
        assert confirmed["route"] == "tool"
        assert confirmed["tool_calls"][0]["status"] == "success"
        assert confirmed["pending_confirmation"] is False
