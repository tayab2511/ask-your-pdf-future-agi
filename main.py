import os
import subprocess
import sys
from functools import partial
from pathlib import Path


if __name__ == "__main__":
    venv = Path(__file__).resolve().parent / ".venv"
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if python.is_file() and Path(sys.prefix).resolve() != venv.resolve():
        try:
            raise SystemExit(subprocess.call([str(python), __file__, *sys.argv[1:]]))
        except KeyboardInterrupt:
            raise SystemExit(130) from None


from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.routes import create_router
from app.demo import install_demo
from src.core.agent import RagAgent
from src.core.config import MAX_UPLOAD_BYTES, ROOT, Settings
from src.core.embeddings import SentenceEmbedder
from src.core.gemini import Gemini
from src.core.store import FaissStore
from src.utills.pdf import extract_chunks
from src.utills.pdf_worker import extract_bounded

UI = ROOT / "src" / "ui"


def create_app(settings: Settings | None = None, *, embedder=None, llm=None) -> FastAPI:
    settings = settings or Settings.from_env()
    cloud = settings.cloud
    store = FaissStore(settings.index_dir, debug=settings.rag_debug, context_tokens=settings.context_tokens,
                       cloud=cloud)
    agent = RagAgent(
        store,
        embedder if embedder is not None else SentenceEmbedder(),
        llm if llm is not None else Gemini(
            settings.gemini_key, settings.gemini_model,
            timeout=cloud.gemini_timeout if cloud else 45,
            gateway_key=settings.future_gateway_key,
            gateway_base_url=settings.future_gateway_base_url,
            gateway_model=settings.future_model,
        ),
        debug=settings.rag_debug,
        extractor=partial(extract_bounded, limits=cloud) if cloud else extract_chunks,
    )
    app = FastAPI(title="Ask Your PDF API", docs_url=None if cloud else "/docs",
                  redoc_url=None if cloud else "/redoc", openapi_url=None if cloud else "/openapi.json")
    if cloud:
        settings.index_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        install_demo(app, cloud, settings.index_dir.parent, UI)
    else:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    @app.middleware("http")
    async def protect_local_requests(request, call_next):
        origin = request.headers.get("origin")
        if not cloud and request.method in {"POST", "DELETE"} and origin and origin != (
            f"{request.url.scheme}://{request.headers.get('host')}"
        ):
            return JSONResponse({"detail": "Cross-origin changes are disabled."}, status_code=403)
        if not cloud and request.method == "POST" and request.url.path == "/api/documents":
            length = request.headers.get("content-length", "")
            if not length.isascii() or not length.isdecimal() or len(length) > 10:
                return JSONResponse({"detail": "A valid upload length is required."}, status_code=411)
            if int(length) > MAX_UPLOAD_BYTES + 65536:
                return JSONResponse({"detail": "The PDF exceeds the 25 MB upload limit."}, status_code=413)
        result = await call_next(request)
        result.headers["X-Content-Type-Options"] = "nosniff"
        result.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        if cloud:
            result.headers["Cache-Control"] = "no-store"
            result.headers["Strict-Transport-Security"] = "max-age=31536000"
        return result
    app.include_router(create_router(agent, store, cloud))
    app.mount("/static", StaticFiles(directory=UI / "static"), name="static")

    def page(name):
        path = UI / name
        if not cloud:
            return FileResponse(path)
        html = path.read_text(encoding="utf-8")
        html = html.replace('<a href="/docs">API docs ↗</a>',
                            '<form method="post" action="/logout"><button type="submit">Sign out</button></form>')
        return HTMLResponse(html.replace("Up to 25 MB", f"Up to {cloud.upload_mb} MB"))

    @app.get("/", include_in_schema=False)
    def upload_page():
        return page("upload.html")

    @app.get("/ask", include_in_schema=False)
    def ask_page():
        return page("ask.html")

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    hosted = bool(os.getenv("RAILWAY_ENVIRONMENT_ID")) or os.getenv("RAG_ENV") == "cloud"
    uvicorn.run(app, host="0.0.0.0" if hosted else "127.0.0.1",
                port=int(os.getenv("PORT", "8000")) if hosted else 8000,
                proxy_headers=False, access_log=not hosted, timeout_graceful_shutdown=75)
