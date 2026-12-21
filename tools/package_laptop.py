"""노트북으로 옮길 소스와 설치 안내를 압축한다."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "school-helper-laptop.zip"
TOP_LEVEL = (
    "app.py",
    "launch_laptop.py",
    "requirements.txt",
    "requirements-audio-test.txt",
    "README.md",
    "LAPTOP_SETUP.md",
    "ARCHITECTURE.md",
    "ENGINE_OPTIONS.md",
)


def files_to_include():
    for name in TOP_LEVEL:
        yield ROOT / name
    for directory in ("web", "tests", "tools"):
        for path in sorted((ROOT / directory).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                yield path


def main():
    with ZipFile(OUTPUT, "w", ZIP_DEFLATED) as archive:
        for path in files_to_include():
            archive.write(path, Path("school-helper") / path.relative_to(ROOT))
    print(f"Created: {OUTPUT} ({OUTPUT.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
