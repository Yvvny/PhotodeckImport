import os
import sys
from pathlib import Path

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    load_dotenv = None


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _load_simple_dotenv(dotenv_path: Path) -> None:
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or key in os.environ:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ[key] = value


def _load_dotenv_files() -> None:
    env_paths = []
    if getattr(sys, "frozen", False):
        env_paths.append(Path(sys.executable).resolve().parent / ".env")
    env_paths.append(PROJECT_ROOT / ".env")

    loaded: set[str] = set()
    for env_path in env_paths:
        key = str(env_path)
        if key in loaded or not env_path.exists():
            continue
        if load_dotenv is not None:
            load_dotenv(dotenv_path=env_path, override=False)
        else:
            _load_simple_dotenv(env_path)
        loaded.add(key)


_load_dotenv_files()


def _as_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _default_data_dir() -> Path:
    env_dir = os.getenv("PHOTODECK_IMPORT_DATA_DIR")
    if env_dir:
        return Path(env_dir)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return PROJECT_ROOT


DATA_DIR = _default_data_dir()
LOG_FILE = str(DATA_DIR / "run.log")
PID_UI_PREVIEW_DIR = str(DATA_DIR / "_pid_preview")
PID_INDEX_CACHE_FILE = str(DATA_DIR / "pid_index.json")

PHOTODECK_ROOT = os.getenv("PHOTODECK_ROOT", r"T:\DAMY")
SOURCE_LABEL_NAME = os.getenv("PHOTODECK_SOURCE_LABEL", "Photodeck Other")
DEST_LABEL_NAME = os.getenv("PHOTODECK_DEST_LABEL", "Photodeck picked")
GMAIL_QUERY = os.getenv("PHOTODECK_GMAIL_QUERY", "")
ENABLE_MOVING = _as_bool("PHOTODECK_ENABLE_MOVING", True)
ORDERS_DIR_NAME = os.getenv("PHOTODECK_ORDERS_DIR", "orders")
ORDERS_EXCEL_NAME = os.getenv("PHOTODECK_ORDERS_EXCEL", "orders_summary.xlsx")
ENABLE_PID_RESOLUTION_UI = _as_bool("PHOTODECK_PID_UI", True)
ENABLE_PID_INDEX_CACHE = _as_bool("PHOTODECK_PID_INDEX_CACHE", True)
PID_INDEX_TTL_HOURS = int(os.getenv("PHOTODECK_PID_INDEX_TTL_HOURS", "24"))

USE_HTML_RENDERER = _as_bool("PHOTODECK_USE_HTML_RENDERER", True)
INCLUDE_META_IN_PDF = _as_bool("PHOTODECK_INCLUDE_META_IN_PDF", False)
APPEND_UNREFERENCED_IMAGES = _as_bool("PHOTODECK_APPEND_UNREFERENCED_IMAGES", False)
CHROMIUM_PDF_MARGIN_IN = float(os.getenv("PHOTODECK_CHROMIUM_PDF_MARGIN_IN", "0.2"))
EXACT_PDF_LAYOUT = _as_bool("PHOTODECK_EXACT_PDF_LAYOUT", True)
CHROMIUM_EXECUTABLE = os.getenv("PHOTODECK_CHROMIUM_EXECUTABLE", "").strip()

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
TOKEN_FILE = str(DATA_DIR / "token.json")
CREDENTIALS_FILE = str(DATA_DIR / "credentials.json")
