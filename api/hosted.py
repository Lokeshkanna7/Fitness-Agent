import os
import re
import uvicorn

from api.deployment import secure_settings
from database.connection import postgres_engine
from database.readiness import check


def main():
    if os.getenv("FITNESS_DEPLOYMENT") != "production":
        raise SystemExit("Hosted service requires production mode.")

    stage = "Environment variables"

    try:
        host = os.getenv("FITNESS_BACKEND_HOST", "")
        secret = os.getenv("FITNESS_PROXY_SECRET", "")

        print(
            "AUTH_MODE valid:",
            os.getenv("FITNESS_AUTH_MODE") == "owner",
            flush=True
        )

        print(
            "BACKEND_HOST valid:",
            bool(re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host))
            and host not in ("localhost", "127.0.0.1"),
            flush=True
        )

        print(
            "PROXY_SECRET valid:",
            len(secret) >= 32,
            flush=True
        )

        print(
            "DATABASE_URL present:",
            bool(os.getenv("FITNESS_DATABASE_URL")),
            flush=True
        )

        secure_settings(
            "production",
            os.getenv("FITNESS_AUTH_MODE", "")
        )

        print("PASS: Environment variables", flush=True)

        stage = "Database URL validation"

        engine = postgres_engine(
            os.environ["FITNESS_DATABASE_URL"],
            deployment="production"
        )

        print("PASS: Database URL validation", flush=True)

        stage = "Database connectivity and TLS"

        try:
            with engine.connect() as conn:
                conn.exec_driver_sql("SELECT 1")

            print("PASS: Database connectivity", flush=True)

        finally:
            engine.dispose()

        stage = "Database schema and owner verification"

        result = check()

        if not result["ready"]:
            raise RuntimeError("Database not ready")

        print("PASS: Database schema and owner", flush=True)

        stage = "Server port"

        port = int(os.getenv("PORT", "10000"))

        if not 1 <= port <= 65535:
            raise ValueError("Invalid port")

    except Exception as error:
        print(f"FAILED: {stage}", flush=True)
        print(f"Error type: {type(error).__name__}", flush=True)

        detail = str(error).lower()

        if "certificate" in detail or "ssl" in detail:
            print("Hint: TLS certificate issue", flush=True)

        elif "password authentication failed" in detail:
            print("Hint: Incorrect database credentials", flush=True)

        elif "timeout" in detail:
            print("Hint: Database connection timeout", flush=True)

        raise SystemExit("Hosted preflight failed.") from None

    print("Hosted preflight passed. Starting one worker.", flush=True)

    uvicorn.run(
        "api.main:app",
        host="0.0.0.0",
        port=port,
        workers=1,
        access_log=False
    )


if __name__ == "__main__":
    main()