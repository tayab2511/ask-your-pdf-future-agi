import logging
from pathlib import PureWindowsPath
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile

from src.core.agent import RagAgent
from src.core.config import DEFAULT_CHUNK_SIZE, MAX_CHUNK_SIZE, MAX_UPLOAD_BYTES, MIN_CHUNK_SIZE
from src.core.embeddings import EmbeddingUnavailable
from src.core.gemini import GenerationUnavailable
from src.core.schemas import Answer, Document, Question
from src.core.store import DocumentNotFound, FaissStore, StorageLimit
from src.utills.pdf import InvalidPdf

logger = logging.getLogger(__name__)


def create_router(agent: RagAgent, store: FaissStore, cloud=None) -> APIRouter:
    router = APIRouter(prefix="/api")
    max_upload = cloud.upload_mb * 1024**2 if cloud else MAX_UPLOAD_BYTES

    @router.get("/health")
    def health():
        return {"status": "ok"}

    @router.get("/documents", response_model=list[Document])
    def documents():
        return store.list_documents()

    @router.delete("/documents/{document_id}", status_code=204)
    def remove_document(document_id: UUID):
        try:
            store.remove(document_id)
        except DocumentNotFound as error:
            raise HTTPException(404, str(error)) from error
        return Response(status_code=204)

    @router.post("/documents", response_model=Document, status_code=201)
    def upload_pdf(
        file: Annotated[UploadFile, File()],
        chunk_size: Annotated[int, Form(ge=MIN_CHUNK_SIZE, le=MAX_CHUNK_SIZE)] = DEFAULT_CHUNK_SIZE,
    ):
        try:
            filename = PureWindowsPath(file.filename or "").name
            if not filename.lower().endswith(".pdf"):
                raise HTTPException(415, "Choose a PDF file.")
            data = file.file.read(max_upload + 1)
            if len(data) > max_upload:
                raise HTTPException(413, "The PDF exceeds the configured upload limit.")
            if b"%PDF-" not in data[:1024]:
                raise HTTPException(422, "This file could not be read as a PDF.")
            return agent.ingest(filename, data, chunk_size)
        except InvalidPdf as error:
            raise HTTPException(422, str(error)) from error
        except StorageLimit as error:
            raise HTTPException(409, str(error)) from error
        except EmbeddingUnavailable as error:
            logger.exception("PDF embedding model unavailable")
            raise HTTPException(503, str(error)) from error
        except HTTPException:
            raise
        except Exception as error:
            logger.exception("PDF indexing failed")
            raise HTTPException(500, "PDF indexing failed. Check the server log for the error.") from error
        finally:
            file.file.close()

    @router.get("/documents/{document_id}", response_model=Document)
    def document(document_id: UUID):
        try:
            return store.get(document_id)
        except DocumentNotFound as error:
            raise HTTPException(404, str(error)) from error

    @router.post("/documents/{document_id}/questions", response_model=Answer, response_model_exclude_none=True)
    def ask_question(document_id: UUID, body: Question):
        question = body.question.strip()
        if not question:
            raise HTTPException(422, "Enter a question.")
        if cloud and len(question) > cloud.question_chars:
            raise HTTPException(422, "The question exceeds the demo length limit.")
        try:
            return agent.ask(document_id, question, body.additional_document_ids, body.mode)
        except DocumentNotFound as error:
            raise HTTPException(404, str(error)) from error
        except GenerationUnavailable as error:
            raise HTTPException(503, str(error)) from error
        except EmbeddingUnavailable as error:
            logger.exception("PDF embedding model unavailable")
            raise HTTPException(503, str(error)) from error
        except Exception as error:
            logger.exception("PDF retrieval failed")
            raise HTTPException(500, "PDF retrieval failed. Check the server log.") from error

    return router
