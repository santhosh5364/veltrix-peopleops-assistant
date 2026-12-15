from __future__ import annotations

import json
import threading
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.schemas import ChatRequest, ChatResponse, HealthResponse
from app.config import get_settings
from app.data_access.db import get_connection, init_extra_tables
from app.ingestion.pipeline import IngestionPipeline
from app.orchestration.chat_service import ChatService
from app.privacy.logging_utils import configure_logging, get_logger
from app.retrieval.eligibility import DocumentMeta
from app.retrieval.retriever import Retriever
from app.retrieval.store import VectorStore

logger = get_logger(__name__)
settings = get_settings()
configure_logging(settings.log_level)

vector_store = VectorStore(settings.index_dir, settings.embedding_model)
pipeline = IngestionPipeline(settings, vector_store)
chat_service: ChatService | None = None
startup_error: str | None = None


def _load_documents() -> list[DocumentMeta]:
    path = settings.index_dir / "documents.json"
    if not path.exists():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [
        DocumentMeta(
            doc_id=item["doc_id"],
            file=item["file"],
            title=item["title"],
            doc_type=item["doc_type"],
            regions=tuple(item["regions"]),
            effective_date=date.fromisoformat(item["effective_date"]),
            access_level=item["access_level"],
        )
        for item in raw
    ]


def _bootstrap() -> None:
    global chat_service, startup_error
    try:
        connection = get_connection(settings.db_path)
        init_extra_tables(connection)
        connection.close()

        logger.info("Running ingestion against mounted corpus")
        pipeline.run()
        documents = pipeline.state.documents or _load_documents()
        retriever = Retriever(
            vector_store=vector_store,
            documents=documents,
            max_corpus_tokens=settings.max_corpus_tokens,
        )
        chat_service = ChatService(settings=settings, retriever=retriever)
        pipeline.state.ready = True
        startup_error = None
        logger.info("Service ready")
    except Exception as exc:
        startup_error = str(exc)
        pipeline.state.ready = False
        logger.exception("Startup failed: %s", exc)


@asynccontextmanager
async def lifespan(_: FastAPI):
    thread = threading.Thread(target=_bootstrap, daemon=True)
    thread.start()
    yield


app = FastAPI(title="Veltrix PeopleOps Assistant", lifespan=lifespan)


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse | JSONResponse:
    if pipeline.state.ready and chat_service is not None:
        return HealthResponse(status="ok")
    detail: dict = {"status": "starting"}
    if startup_error:
        detail = {"status": "error", "detail": startup_error}
    return JSONResponse(status_code=503, content=detail)


@app.post("/chat", response_model=ChatResponse)
def chat(
    body: ChatRequest,
    x_employee_id: Annotated[str | None, Header(alias="X-Employee-Id")] = None,
) -> ChatResponse:
    if not x_employee_id:
        raise HTTPException(status_code=401, detail="X-Employee-Id header is required")
    if chat_service is None or not pipeline.state.ready:
        raise HTTPException(status_code=503, detail="Service is still starting")

    try:
        result = chat_service.handle_chat(
            session_id=body.session_id,
            message=body.message,
            employee_id=x_employee_id,
        )
        return ChatResponse(**result)
    except PermissionError as exc:
        if str(exc) == "unknown_employee":
            raise HTTPException(
                status_code=401, detail="Unknown employee id"
            ) from exc
        if str(exc) == "session_mismatch":
            raise HTTPException(
                status_code=403,
                detail="session_id belongs to another employee",
            ) from exc
        raise
    except Exception as exc:
        logger.exception("Chat failed: %s", exc)
        raise HTTPException(status_code=500, detail="Internal error") from exc


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": exc.errors()})
