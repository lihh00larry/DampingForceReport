import os
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from datetime import datetime, timezone
from zipfile import ZIP_DEFLATED, ZipFile

from version import APP_VERSION


ROOT = Path(__file__).resolve().parent
RELEASE_FILES = (
    "AI_AGENT_REPLICATION.md",
    "app.py", "version.py", "portable_analyzer_bridge.py", "requirements-server.txt", "build_offline.py",
    "offline_viewer.html", "offline_viewer.js", "offline_model.js", "offline_excel.js",
    "build_production.py", "production_viewer.html", "production_viewer.js", "production_model.js",
    "test_production.py", "test_production_model.js",
    "README.md", "\u90e8\u7f72\u8bf4\u660e.md",
    "test_offline.py", "test_pq_module.py", "test_offline_model.js", "test_offline_excel.js",
    "package_release.py", "package.cmd", "test_package_release.py",
    "test_batch_integration.py", "test_local_decrypt.js",
    "requirements-mes.txt", "test_mes_workspace.py", "MES_WORKSPACE.md",
)
RELEASE_DIRS = ("templates", "static", "damping_batch", "mes_workspace")
EXCLUDED_DIRS = {
    "data", "dist", ".venv", ".vscode", "__pycache__", ".git",
    "\u751f\u6210\u7ed3\u679c", "\u6807\u7b7e\u6570\u636e\u5e93", "uploads",
}
EXCLUDED_SUFFIXES = {".xlsx", ".xls", ".xlsm", ".pyc", ".pyo"}
MANIFEST_NAME = "MANIFEST.sha256.json"


def release_files(root):
    files = []
    for name in RELEASE_FILES:
        path = root / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Missing required file or unsupported symbolic link: {path}")
        files.append(path)
    for name in RELEASE_DIRS:
        directory = root / name
        if not directory.is_dir() or directory.is_symlink():
            raise ValueError(f"Missing required directory or unsupported symbolic link: {directory}")
        for current, dirs, names in os.walk(directory, followlinks=False):
            current = Path(current)
            for entry in dirs + names:
                if (current / entry).is_symlink():
                    raise ValueError(f"Unsupported symbolic link: {current / entry}")
            dirs[:] = sorted(d for d in dirs if d.lower() not in EXCLUDED_DIRS)
            for entry in sorted(names):
                path = current / entry
                if entry in {"workspace.sqlite3", "workspace.sqlite3-wal", "workspace.sqlite3-shm", "workspace.sqlite3-journal"}:
                    continue
                is_analyzer_dir = name == "damping_batch"
                if entry.startswith("~$") or (not is_analyzer_dir and path.suffix.lower() in EXCLUDED_SUFFIXES):
                    continue
                if entry == "\u79bb\u7ebf\u66f2\u7ebf\u5206\u6790.html":
                    continue
                files.append(path)
    return files


def build_package(root=ROOT):
    root = Path(root).resolve()
    files = release_files(root)
    output_dir = root / "dist"
    if output_dir.is_symlink():
        raise ValueError(f"Unsupported symbolic link: {output_dir}")
    output_dir.mkdir(exist_ok=True)
    output = output_dir / f"webapp_{APP_VERSION}.zip"
    fd, temporary = tempfile.mkstemp(prefix="release-", suffix=".tmp", dir=output_dir)
    os.close(fd)
    temporary = Path(temporary)
    try:
        manifest = []
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as archive:
            for path in files:
                archive.write(path, path.relative_to(root).as_posix())
                manifest.append(
                    {
                        "path": path.relative_to(root).as_posix(),
                        "bytes": path.stat().st_size,
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    }
                )
            metadata = {
                "format": 1,
                "version": APP_VERSION,
                "created_at_utc": datetime.now(timezone.utc).isoformat(),
                "files": manifest,
            }
            archive.writestr(
                MANIFEST_NAME,
                json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
            )
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return output


if __name__ == "__main__":
    try:
        result = build_package()
    except (OSError, ValueError) as error:
        print(f"Packaging failed: {error}", file=sys.stderr)
        sys.exit(1)
    print(f"Package created: {result}")
    print(f"Size: {result.stat().st_size:,} bytes")
