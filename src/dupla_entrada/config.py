from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    database_url: str
    readonly_database_url: str | None = (
        None  # role with SELECT only; the agent's tools use it
    )
    readonly_password: SecretStr | None = (
        None  # used only by scripts/create_readonly_role.py
    )
    rate_limit_per_minute: int = 10  # /ask and /resume requests per client address
    daily_token_cap: int = 1_000_000  # LLM tokens per UTC day for the whole service
    trust_proxy: bool = False  # believe X-Forwarded-For (only behind a proxy you run)
    langfuse_public_key: SecretStr | None = (
        None  # tracing is on only when both keys are set
    )
    langfuse_secret_key: SecretStr | None = None
    # Langfuse Cloud. Its UI hands out LANGFUSE_BASE_URL (the older name is LANGFUSE_HOST): accept both.
    # The default is the EU region; a US project needs https://us.cloud.langfuse.com.
    langfuse_host: str = Field(
        default="https://cloud.langfuse.com",
        validation_alias=AliasChoices("langfuse_host", "langfuse_base_url"),
    )
    # keeps production traces and scores apart from local runs; the deploy sets "production"
    langfuse_tracing_environment: str = "development"
    langfuse_release: str | None = None  # set it to override the commit below
    railway_git_commit_sha: str | None = None  # set by Railway on a deploy
    voyage_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    generation_provider: str = "openai"  # "openai" or "anthropic"
    generation_model: str = ""  # empty: use the provider default below
    # Jev gate in `classify` (graph/gate.py): off unless one of the two keys is set
    typesafe_api_key: SecretStr | None = None
    ai_gateway_api_key: SecretStr | None = None
    jev_threshold: float = 0.9  # P(out_of_scope) needed to refuse; tuned on dev
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def release(self) -> str | None:
        """The code version written on each trace. An empty variable counts as unset."""
        return self.langfuse_release or self.railway_git_commit_sha or None

    @property
    def tools_database_url(self) -> str:
        """What the agent's tools connect with: the read-only role when it is configured."""
        return self.readonly_database_url or self.database_url


settings = Config()
