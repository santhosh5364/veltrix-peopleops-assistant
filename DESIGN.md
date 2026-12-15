# DESIGN

## Ingestion: tables and scanned documents

Loaders in `app/ingestion/loaders.py` handle each corpus format:

- PDF via PyMuPDF text extraction, plus `page.find_tables()` rendered as markdown tables
- DOCX via `python-docx`, including table-to-markdown conversion
- HTML via BeautifulSoup + markdownify
- Markdown as plain text

If a PDF page has no text layer (the hybrid-work memo), the loader runs OCR. Primary path is Tesseract (`pytesseract`). If Tesseract yields nothing, OpenAI vision is used as fallback. No corpus facts are hardcoded.

Holiday calendars are parsed in `app/ingestion/holidays.py` during ingestion and written to the `holidays` table. Those structured rows do not count toward the 3,000-token corpus budget.

## Chunking and retrieval

Chunking (`app/ingestion/chunker.py`) splits on headings when present, otherwise by sized paragraphs, and keeps a locator (heading or `p. N`).

Retrieval uses local `sentence-transformers/all-MiniLM-L6-v2` embeddings and FAISS (`app/retrieval/store.py`). Before search, `Retriever` computes the eligible `doc_id` set for the requester’s role, region, and reference date, then hard-filters hits to that set. Restricted documents are never embedded into the LLM prompt.

Packed context is capped with `tiktoken` `cl100k_base` in `app/retrieval/tokens.py`. Every chat turn logs `corpus_tokens`.

Why this design: local embeddings keep the service runnable with only an LLM API; pre-filtering by eligibility enforces must-pass access control; token packing makes the budget auditable.

## Section 5 eligibility and precedence

Implemented in `app/retrieval/eligibility.py`:

1. Filter by access level, region/`GLOBAL`, and `effective_date <= reference_date`
2. Rank conflicts by authority → regional scope → recency
3. If still tied, keep both winners
4. Upcoming docs are those that would win on their own effective date

The orchestrator also passes upcoming-change notes into the prompt so the assistant can mention them with citations.

## Access control map

| Concern | Where enforced |
| --- | --- |
| Document visibility | `filter_eligible_documents`, `Retriever.retrieve`, `VectorStore.search(allowed_doc_ids=...)` |
| Leave read permissions | `LeaveTools.can_view_employee`, `get_leave_balance`, `list_leave_requests` |
| Team leave | `LeaveTools.get_team_leave` (managers only) |
| Write self-only | `validate_apply_leave` / `apply_leave`, `validate_cancel_leave` / `cancel_leave` |
| Session ownership | `ChatService.handle_chat` → HTTP 403 on mismatch |
| Identity source of truth | DB lookup from `X-Employee-Id` only |

## Personal data handling

- Logs pass through `PrivacyFilter` in `app/privacy/logging_utils.py`, which masks emails and strips phone-like strings.
- Answers/tool args never include phone numbers; emails are masked with `mask_email`.
- LLM prompts receive requester `employee_id`, role, region, and level. Names/emails/phones are omitted unless a permitted team-leave response needs a masked email/name for a direct report.

## Failure modes found and fixed

1. **Cached index vs replaced corpus** – always re-ingest on startup so modified evaluation corpora are reflected.
2. **Write tools executing immediately** – validation returns `pending_confirmation`; execution happens only after an explicit user confirmation in the same session.
3. **Weekend/holiday edge cases** – working-day helper unit-tested for weekends, holidays, and mixed ranges.
4. **Session hijack** – first employee to use a `session_id` owns it; later mismatched headers get 403.

## Scale note (10,000 documents)

What breaks first: synchronous full-corpus embedding at startup and a single in-memory FAISS flat index.

Fix: incremental ingestion with content hashing, ANN index (IVF/HNSW), metadata filtering pushed into the vector DB, and background workers so `/health` can become ready before the full corpus is warm while still gating chat on per-shard readiness.
