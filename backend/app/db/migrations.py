"""Database migrations (placeholder for future)."""

MIGRATIONS: list[tuple[str, str]] = [
    # Future migrations would go here
    # Example:
    # ("001_add_index", "CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);"),
]


def run_migrations() -> None:
    """Run pending migrations."""
    # Deferred SDK, platform or service import avoids eager cycles.
    from app.db.connection import transaction  # noqa: PLC0415

    for _name, sql in MIGRATIONS:
        with transaction() as conn:
            conn.execute(sql)
