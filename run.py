import uvicorn

from app.config import get_settings


def main() -> None:
    settings = get_settings()
    shown_host = "127.0.0.1" if settings.host in ("0.0.0.0", "::") else settings.host
    print(f"ReelBrainSave running at http://{shown_host}:{settings.port}")
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, log_level="info")


if __name__ == "__main__":
    main()
