import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent  # vaidh-workspace/backend
load_dotenv(BASE_DIR / ".env")
WORKSPACE_ROOT = BASE_DIR.parent  # vaidh-workspace
SAMPLE_DATA_DIR = WORKSPACE_ROOT / "sample_data"

STORAGE_DIR = Path(os.getenv("VAIDH_STORAGE_DIR", str(BASE_DIR / "storage")))
FILES_DIR = Path(os.getenv("VAIDH_FILES_DIR", str(STORAGE_DIR / "files")))
DB_PATH = Path(os.getenv("VAIDH_DB_PATH", str(STORAGE_DIR / "vaidh.db")))
MASTER_KEY_PATH = STORAGE_DIR / ".master.key"

SECRET_KEY = os.getenv("VAIDH_SECRET_KEY", "vaidh-local-prototype-session-secret-2026")
AI_MODE = os.getenv("VAIDH_AI_MODE", "demo")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
FIREBASE_PROJECT_ID = os.getenv("FIREBASE_PROJECT_ID", "").strip()
MAX_UPLOAD_BYTES = int(os.getenv("VAIDH_MAX_UPLOAD_BYTES", str(15 * 1024 * 1024)))  # 15 MB
ALLOWED_EXTENSIONS = {".docx", ".pdf", ".txt", ".md"}

CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "VAIDH_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
    ).split(",")
    if origin.strip()
]
