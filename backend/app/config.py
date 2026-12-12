from pydantic_settings import BaseSettings
from pydantic import Field
from typing import List


class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/assessment_db"
    REDIS_URL: str = "redis://localhost:6379/0"

    JWT_SECRET: str = "change-me-to-a-random-secret-key"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Gemini credentials/model come ONLY from the .env file / environment.
    # Never hardcode the key in source or commit it.
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.8-flash"
    # Comma-separated models tried in order if GEMINI_MODEL is overloaded (503/429)
    # or timing out. Set to empty to disable fallback.
    GEMINI_FALLBACK_MODELS: str = "gemini-3.5-flash,gemini-3.5-flash-lite"
    # Optional pricing (USD per 1M tokens) used ONLY for the super-admin cost
    # estimate. Leave at 0 to show token counts without a cost figure.
    GEMINI_INPUT_PRICE_PER_M: float = 0.0
    GEMINI_OUTPUT_PRICE_PER_M: float = 0.0
    SARVAM_API_KEY: str = ""

    CONTENT_STORAGE_PATH: str = "./data"
    OTP_EXPIRY_SECONDS: int = 300

    # SMTP Email Configuration
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""

    CORS_ORIGINS: List[str] = Field(default=["http://localhost:5173"])

    FIXED_ROOT_FOLDERS: List[str] = Field(
        default=[
            "Subjectwise Content",
            "Examination Content",
            "Job Description-Based",
        ]
    )

    # extra="ignore": stale keys in .env (e.g. old OLLAMA_*) must not crash startup.
    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}


settings = Settings()
