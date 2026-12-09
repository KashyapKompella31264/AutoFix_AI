"""Start only the protected loopback demo; never opens a tunnel."""

import sys
from pathlib import Path

from dotenv import load_dotenv


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    settings = root / ".env.deployment.local"
    if not settings.is_file():
        raise SystemExit("Create .env.deployment.local using DEPLOYMENT.md first")
    load_dotenv(settings, override=True, encoding="utf-8-sig")
    sys.path.insert(0, str(root / "backend"))
    # Settings must be loaded before app/SDK initialization.
    import uvicorn  # noqa: PLC0415

    from app.config import config  # noqa: PLC0415

    if not config.deployment_mode or not config.demo_mode:
        raise SystemExit("Protected demo mode is required")
    config.validate_deployment()
    uvicorn.run("app.main:app", host="127.0.0.1", port=8001, workers=1, proxy_headers=False)


if __name__ == "__main__":
    main()
