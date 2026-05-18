from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env.example", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    BOT_TOKEN: str
    ADMIN_TELEGRAM_ID: int
    DIGEST_CHAT_ID: int
    GOOGLE_SERVICE_ACCOUNT_JSON: str
    GOOGLE_SHEETS_ID: str
    YOUGILE_API_KEY: str
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen2.5:7b"
    OLLAMA_TIMEOUT_SECONDS: int = 300
    JUNIOR_PROVIDER: str = "off"
    JUNIOR_MODE: str = "dry-run"
    OLLAMA_JUNIOR_MODEL: str = "qwen2.5:7b"
    WHISPER_MODEL: str = "small"
    WHISPER_LANGUAGE: str = "ru"
    WHISPER_BEAM_SIZE: int = 5
    WHISPER_VAD_FILTER: bool = True
    DIGEST_TIME: str = "09:00"
    CALCULATORS_DIR: str
    DATA_DIR: str


config = Settings()
