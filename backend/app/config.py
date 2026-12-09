"""Application configuration using Pydantic Settings."""

import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_AUTH_TOKEN_LENGTH = 32
MVP_MAX_ATTEMPTS = 3
MVP_MAX_TOOL_CALLS = 30
MVP_MAX_LLM_CALLS = 20
MVP_JOB_TIMEOUT = 600
MVP_TEST_TIMEOUT = 120
MVP_MAX_CPUS = 2
MVP_MAX_PIDS = 128


def find_project_root() -> Path:
    """Resolve the repository root independently of cwd or credential files."""
    return Path(__file__).resolve().parents[2]


PROJECT_ROOT = find_project_root()
ENV_FILE = PROJECT_ROOT / ".env"
# Nested settings and both SDKs must see the same canonical environment.
# Existing process variables take precedence; never write to the credential file.
load_dotenv(ENV_FILE, override=False)


class SandboxConfig(BaseSettings):
    """Docker sandbox resource limits."""

    memory: str = Field(default="2g", description="Memory limit (e.g., 2g, 1500m)")
    image: str = Field(
        default="autofix-tools:latest", description="Prepared offline dependency image"
    )
    cpus: float = Field(default=2.0, description="CPU limit")
    pids: int = Field(default=128, description="Process limit")
    test_timeout: int = Field(
        default=120, validation_alias="TEST_TIMEOUT_SECONDS", description="Test timeout in seconds"
    )

    report_retrieval_timeout: float = Field(
        default=30, ge=1, le=120, validation_alias="REPORT_RETRIEVAL_TIMEOUT_SECONDS"
    )
    report_retrieval_max_attempts: int = Field(
        default=3, ge=1, le=3, validation_alias="REPORT_RETRIEVAL_MAX_ATTEMPTS"
    )

    model_config = SettingsConfigDict(env_prefix="SANDBOX_")


class AgentConfig(BaseSettings):
    """Agent behavior limits."""

    max_concurrent_jobs: int = Field(default=1, ge=1)
    max_repair_attempts: int = Field(default=3, ge=1)
    max_tool_calls: int = Field(default=30, ge=1)
    max_llm_calls: int = Field(default=20, ge=1)
    job_timeout: int = Field(
        default=600,
        ge=60,
        validation_alias="JOB_TIMEOUT_SECONDS",
        description="Job wall-time in seconds",
    )

    # Field names already start with max_; adding MAX_ would double the prefix.
    model_config = SettingsConfigDict(env_prefix="", populate_by_name=True)


class MLflowConfig(BaseSettings):
    """MLflow/Databricks tracking configuration."""

    enabled: bool = Field(default=True)
    tracking_uri: str = Field(default="databricks")
    experiment_id: str | None = Field(default=None, alias="MLFLOW_EXPERIMENT_ID")
    live_experiment_id: str | None = Field(default=None, alias="MLFLOW_LIVE_EXPERIMENT_ID")
    databricks_host: str | None = Field(default=None, validation_alias="DATABRICKS_HOST")
    databricks_token: str | None = Field(
        default=None, validation_alias="DATABRICKS_TOKEN", repr=False
    )

    model_config = SettingsConfigDict(
        env_prefix="MLFLOW_",
        populate_by_name=True,
    )

    def missing_credentials(self) -> list[str]:
        return [
            name
            for name, value in (
                ("DATABRICKS_HOST", self.databricks_host),
                ("DATABRICKS_TOKEN", self.databricks_token),
                ("MLFLOW_EXPERIMENT_ID", self.experiment_id),
            )
            if not value or not value.strip()
        ]

    def configure_environment(self) -> None:
        """Export validated settings under the names consumed by Databricks."""
        missing = self.missing_credentials()
        if missing:
            raise ValueError("Missing environment variables: " + ", ".join(missing))
        assert self.databricks_host and self.databricks_token
        os.environ["DATABRICKS_HOST"] = self.databricks_host.strip()
        os.environ["DATABRICKS_TOKEN"] = self.databricks_token.strip()
        os.environ["MLFLOW_TRACKING_URI"] = self.tracking_uri
        os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "10")
        os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")

    def safe_error(self, error: Exception) -> str:
        message = str(error)
        for secret in (self.databricks_token, os.environ.get("GEMINI_API_KEY")):
            if secret:
                message = message.replace(secret, "[REDACTED]").replace(
                    secret.strip(), "[REDACTED]"
                )
        return f"{type(error).__name__}: {message}"[:1200]


class AppConfig(BaseSettings):
    """Main application configuration."""

    # Paths (relative to backend/ directory)
    db_path: Path = Field(
        default=Path("./data/autofix.db"), validation_alias=AliasChoices("APP_DB_PATH", "DB_PATH")
    )
    artifact_dir: Path = Field(
        default=Path("./data/artifacts"),
        validation_alias=AliasChoices("APP_ARTIFACT_DIR", "ARTIFACT_DIR"),
    )
    workspace_dir: Path = Field(
        default=Path("./data/workspaces"),
        validation_alias=AliasChoices("APP_WORKSPACE_DIR", "WORKSPACE_DIR"),
    )

    # Public MVP settings are opt-in; existing local workflow stays available.
    deployment_mode: bool = False
    demo_mode: bool = False
    api_auth_token: str = Field(default="", repr=False)
    cors_origins: list[str] = Field(default_factory=list)
    request_limit_per_minute: int = Field(default=120, ge=10, le=1000)
    demo_jobs_per_hour: int = Field(default=3, ge=1, le=10)

    # Frontend
    frontend_origin: str = Field(default="http://localhost:3000")

    # Gemini
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-1.5-flash")

    # Nested configs
    sandbox: SandboxConfig = Field(default_factory=SandboxConfig)
    agent: AgentConfig = Field(default_factory=AgentConfig)
    mlflow: MLflowConfig = Field(default_factory=MLflowConfig)

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE) if ENV_FILE.exists() else ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    def allowed_origins(self) -> list[str]:
        return self.cors_origins or [self.frontend_origin]

    def validate_deployment(self) -> None:
        # A root slash denotes the same origin; other paths remain invalid.
        def normalize(origin: str) -> str:
            parsed = urlsplit(origin)
            return (
                origin[:-1]
                if parsed.path == "/" and not parsed.query and not parsed.fragment
                else origin
            )

        self.cors_origins = [normalize(origin) for origin in self.cors_origins]
        self.frontend_origin = normalize(self.frontend_origin)

        for origin in self.allowed_origins():
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in ("http", "https")
                or not parsed.netloc
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.username
                or "*" in origin
            ):
                raise ValueError("CORS requires explicit origins without paths or wildcards")
        if self.deployment_mode:
            if (
                not self.demo_mode
                or len(self.api_auth_token) < MIN_AUTH_TOKEN_LENGTH
                or not self.cors_origins
            ):
                raise ValueError(
                    "Deployment requires DEMO_MODE, a 32+ character API_AUTH_TOKEN and CORS_ORIGINS"
                )
            for origin in self.cors_origins:
                parsed = urlsplit(origin)
                if parsed.scheme != "https" and parsed.hostname not in {
                    "localhost",
                    "127.0.0.1",
                    "::1",
                }:
                    raise ValueError("External deployment CORS origins must use HTTPS")
            if (
                self.agent.max_concurrent_jobs != 1
                or self.agent.max_repair_attempts > MVP_MAX_ATTEMPTS
                or self.agent.max_tool_calls > MVP_MAX_TOOL_CALLS
                or self.agent.max_llm_calls > MVP_MAX_LLM_CALLS
                or self.agent.job_timeout > MVP_JOB_TIMEOUT
                or not 0 < self.sandbox.test_timeout <= MVP_TEST_TIMEOUT
                or not 0 < self.sandbox.cpus <= MVP_MAX_CPUS
                or not 0 < self.sandbox.pids <= MVP_MAX_PIDS
                or self.sandbox.memory.lower() not in {"2g", "1g", "512m", "1024m", "2048m"}
            ):
                raise ValueError("Deployment resource limits exceed the controlled MVP limits")

    @model_validator(mode="after")
    def resolve_paths(self) -> "AppConfig":
        self.validate_deployment()
        # Ensure data directories exist (relative to backend)
        backend_dir = Path(__file__).resolve().parents[2] / "backend"
        for name in ("db_path", "artifact_dir", "workspace_dir"):
            value = getattr(self, name)
            if not value.is_absolute():
                setattr(self, name, (backend_dir / value).resolve())
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        return self


# Global config instance
config = AppConfig()
