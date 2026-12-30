import hashlib
import os
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from src.core.config import EMBEDDING_MODEL, ROOT


MODEL_DIR = Path(os.getenv("RAG_MODEL_DIR") or ROOT / ".rag-data" / "models" / "minilm-onnx")
MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
ARTIFACTS = (
    ("model.onnx", "onnx/model_quint8_avx2.onnx",
     "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"),
    ("tokenizer.json", "tokenizer.json",
     "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"),
)


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def model_files() -> tuple[Path, Path]:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    paths = []
    for filename, remote_path, digest in ARTIFACTS:
        target = MODEL_DIR / filename
        if not target.is_file() or _digest(target) != digest:
            url = (
                f"https://huggingface.co/{EMBEDDING_MODEL}/resolve/"
                f"{MODEL_REVISION}/{remote_path}?download=true"
            )
            with TemporaryDirectory(dir=MODEL_DIR) as staging:
                temporary = Path(staging) / filename
                with urlopen(url, timeout=45) as response, temporary.open("wb") as output:
                    copyfileobj(response, output)
                if _digest(temporary) != digest:
                    raise OSError(f"Checksum mismatch for {filename}.")
                temporary.replace(target)
        paths.append(target)
    return paths[0], paths[1]
