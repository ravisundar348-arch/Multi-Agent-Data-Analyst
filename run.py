import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

from database.dataset import DB, create

if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parent)
    load_dotenv()
    if not os.getenv("READER_DSN") and not DB.exists():
        archive = Path("olist.zip")
        create(archive if archive.is_file() else None)
    os.environ["LOCAL_UI_KEY"] = secrets.token_urlsafe(36)
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    import uvicorn

    print("Open http://127.0.0.1:8501", flush=True)
    uvicorn.run("api.main:app", host="127.0.0.1", port=8501, access_log=False)
