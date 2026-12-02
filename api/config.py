"""
config.py — App settings via environment variables.

Set these as Lambda env vars in production:
  ASAAR_JWT_SECRET          — long random string (required in prod)
  ASAAR_DYNAMODB_TABLE      — asaar-agent-logs
  ASAAR_AWS_REGION          — us-east-1
  ASAAR_CORS_ORIGINS        — https://asaar-platform.vercel.app (your Vercel URL)

For local dev create api/.env:
  ASAAR_JWT_SECRET=dev-secret-change-in-prod
  ASAAR_DYNAMODB_TABLE=asaar-agent-logs
"""

from functools import lru_cache
from typing import List
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    jwt_secret: str = "dev-secret-CHANGE-IN-PROD"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480  # 8 hours

    dynamodb_table: str = "asaar-agent-logs"
    aws_region: str = "us-east-1"

    # Local dev: set to http://dynamodb-local:8001 to bypass AWS
    dynamodb_endpoint_url: str = ""

    # "local" → read credentials from env vars (no AWS Secrets Manager needed)
    # "aws"   → use AWS Secrets Manager (production)
    secrets_provider: str = "local"

    # Comma-separated list of allowed frontend origins
    cors_origins_raw: str = "http://localhost:5173,http://localhost:3000"

    @property
    def cors_origins(self) -> List[str]:
        return [o.strip() for o in self.cors_origins_raw.split(",") if o.strip()]

    class Config:
        env_file = ".env"
        env_prefix = "ASAAR_"


@lru_cache()
def get_settings() -> Settings:
    return Settings()
