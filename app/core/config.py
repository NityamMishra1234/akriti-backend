"""App configuration.

pydantic-settings automatically reads variables from the .env file.
Example: MONGO_URI in .env becomes settings.mongo_uri here.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # MongoDB
    mongo_uri: str = "mongodb://localhost:27017"
    mongo_db_name: str = "voice_agents"
    
    deepgram_api_key: str = ""
    sarvam_api_key: str = ""
    gemini_api_key: str =""
    groq_api_key: str =""
    # JWT auth
    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24  # 1 day

    # Password reset
    reset_token_expire_minutes: int = 15


settings = Settings()