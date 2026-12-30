import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CHUNK_SIZE = 500
MIN_CHUNK_SIZE = 100
MAX_CHUNK_SIZE = 2000
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_PAGES = 300
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"


@dataclass(frozen=True)
class CloudSettings:
    hosts: tuple[str, ...]
    password: str = field(repr=False)
    secret: str = field(repr=False)
    upload_mb: int = 12
    pages: int = 80
    documents: int = 6
    storage_mb: int = 32
    total_storage_mb: int = 400
    question_chars: int = 800
    requests_minute: int = 45
    questions_day: int = 30
    global_questions_day: int = 250
    uploads: int = 1
    answers: int = 2
    pdf_timeout: int = 45
    gemini_timeout: int = 25
    ocr_pages: int = 20

    @classmethod
    def from_env(cls):
        domain = os.getenv("RAILWAY_PUBLIC_DOMAIN", "")
        hosts = tuple(dict.fromkeys(host.strip().lower() for host in
                                    (os.getenv("RAG_ALLOWED_HOSTS", "") + "," + domain).split(",") if host.strip()))
        password = os.getenv("RAG_DEMO_PASSWORD", "")
        secret = os.getenv("RAG_SESSION_SECRET", "")
        import re
        if not hosts or any(not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host) for host in hosts):
            raise RuntimeError("Configure exact public HTTPS hostnames for cloud mode.")
        if len(password) < 16 or len(secret) < 32:
            raise RuntimeError("Cloud mode requires a demo password and session signing secret.")
        limits = {name: int(os.environ[f"RAG_{name.upper()}"]) for name in cls.__dataclass_fields__
                  if name not in {"hosts", "password", "secret"} and f"RAG_{name.upper()}" in os.environ}
        if any(value < 1 for value in limits.values()):
            raise RuntimeError("Cloud limits must be positive.")
        return cls(hosts, password, secret, **limits)


@dataclass(frozen=True)
class Settings:
    index_dir: Path
    gemini_key: str = field(default="", repr=False)
    gemini_model: str = "gemini-3.5-flash-lite"
    # Future AGI Observe/trace credentials. These are intentionally kept
    # separate from the Gemini provider key and are not used as an LLM key.
    fi_api_key: str = field(default="", repr=False)
    fi_secret_key: str = field(default="", repr=False)
    fi_base_url: str = "https://api.futureagi.com"
    future_gateway_key: str = field(default="", repr=False)
    future_gateway_base_url: str = "https://gateway.futureagi.com/v1"
    future_model: str = ""
    rag_debug: bool = False
    context_tokens: int = 12000
    cloud: CloudSettings | None = None

    @classmethod
    def from_env(cls):
        railway = bool(os.getenv("RAILWAY_ENVIRONMENT_ID"))
        if not railway and os.getenv("RAG_ENV") != "cloud":
            load_dotenv(ROOT / ".env")
        cloud = CloudSettings.from_env() if railway or os.getenv("RAG_ENV") == "cloud" else None
        storage = Path(os.getenv("RAG_STORAGE_DIR") or ("/data/rag" if cloud else ROOT / ".rag-data"))
        return cls(
            index_dir=storage / "faiss",
            gemini_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "").strip() or cls.gemini_model,
            fi_api_key=os.getenv("FI_API_KEY", "").strip(),
            fi_secret_key=os.getenv("FI_SECRET_KEY", "").strip(),
            fi_base_url=os.getenv("FI_BASE_URL", "https://api.futureagi.com").strip(),
            future_gateway_key=os.getenv("FUTURE_AGI_GATEWAY_KEY", "").strip(),
            future_gateway_base_url=os.getenv("FUTURE_AGI_GATEWAY_BASE_URL", "https://gateway.futureagi.com/v1").strip().rstrip("/"),
            future_model=os.getenv("FUTURE_AGI_MODEL", "").strip(),
            rag_debug=not cloud and os.getenv("RAG_DEBUG", "").strip().lower() in {"1", "true", "yes"},
            context_tokens=max(256, int(os.getenv("RAG_CONTEXT_TOKENS") or "12000")),
            cloud=cloud,
        )
