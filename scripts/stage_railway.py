"""Create an allowlisted Railway upload directory and print its absolute path."""
from pathlib import Path
from shutil import copy2
from tempfile import mkdtemp


def stage():
    root = Path(__file__).resolve().parents[1]
    staging_root = root / ".rag-data"
    staging_root.mkdir(exist_ok=True)
    target = Path(mkdtemp(prefix="railway-source-", dir=staging_root))
    files = [root / name for name in (
        "Dockerfile", "docker-entrypoint.sh", "main.py", "requirements.txt", ".dockerignore", ".railwayignore",
    )]
    files.extend(path for directory in ("app", "src") for path in (root / directory).rglob("*")
                 if path.is_file() and (path.suffix == ".py" or
                                        (root / "src/ui") in path.parents and path.suffix in {".html", ".css", ".js"}))
    for source in files:
        if source.resolve() != source.absolute():
            raise RuntimeError("Symlinked source is not allowed in a deploy.")
        destination = target / source.relative_to(root)
        destination.parent.mkdir(parents=True, exist_ok=True)
        copy2(source, destination)
    return target


if __name__ == "__main__":
    print(stage())
