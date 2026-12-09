import argparse
from datetime import datetime
import os
from pathlib import Path
import sys
import zipfile

sys.dont_write_bytecode = True

PROJECT_ROOT = Path(__file__).resolve().parent

EXCLUDED_DIRS = {
    "node_modules",
    ".next",
    "out",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".venv",
    "venv",
    ".git",
    ".idea",
    ".vscode",
    "storage",
    "sample_pdfs",
    "dist",
    "build",
}

EXCLUDED_FILES = {
    ".env",
    ".DS_Store",
    "Thumbs.db",
}

EXCLUDED_SUFFIXES = (
    ".pyc",
    ".pyo",
    ".log",
    ".zip",
    ".db",
    ".db-wal",
    ".db-shm",
)


def create_project_zip(output_path: Path | None = None, include_samples: bool = False) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = (output_path or (PROJECT_ROOT / f"AgroDairy_Utils_{stamp}.zip")).resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)

    skip_dirs = set(EXCLUDED_DIRS)
    if include_samples:
        skip_dirs.discard("sample_pdfs")

    file_count = 0
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, dirs, files in os.walk(PROJECT_ROOT, topdown=True):
            dirs[:] = sorted(d for d in dirs if d not in skip_dirs and not d.endswith(".egg-info"))
            root_path = Path(root)

            for fname in sorted(files):
                if fname in EXCLUDED_FILES or fname.lower().endswith(EXCLUDED_SUFFIXES):
                    continue
                full_path = root_path / fname
                if full_path.resolve() == dest:
                    continue
                rel = full_path.relative_to(PROJECT_ROOT)
                zf.write(full_path, arcname=str(Path("AgroDairy Docs") / rel))
                file_count += 1

    size_kb = dest.stat().st_size / 1024.0
    print(f"[OK] ZIP yaradildi: {dest}")
    print(f"[INFO] Fayl sayi: {file_count} | Olcu: {size_kb:.1f} KB")
    return dest


def main() -> None:
    parser = argparse.ArgumentParser(description="Package AgroDairy Docs cleanly into a ZIP archive.")
    parser.add_argument("-o", "--output", type=Path, default=None, help="Output ZIP file path")
    parser.add_argument("--include-samples", action="store_true", help="Include sample_pdfs folder")
    args = parser.parse_args()
    create_project_zip(output_path=args.output, include_samples=args.include_samples)


if __name__ == "__main__":
    main()
