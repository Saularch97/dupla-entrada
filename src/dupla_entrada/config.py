from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    database_url: str
    voyage_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    generation_provider: str = "openai"  # "openai" or "anthropic"
    generation_model: str = ""  # empty: use the provider default below
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Config()
