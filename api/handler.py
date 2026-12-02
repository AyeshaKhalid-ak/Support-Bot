"""
handler.py — AWS Lambda entry point via Mangum.

Mangum wraps the FastAPI app so API Gateway can invoke it as a Lambda function.

Lambda configuration:
  Runtime:  Python 3.11
  Handler:  handler.handler
  Timeout:  29 seconds (API Gateway max)
  Memory:   512 MB

Required Lambda environment variables:
  ASAAR_JWT_SECRET          — long random secret for JWT signing
  ASAAR_DYNAMODB_TABLE      — asaar-agent-logs
  ASAAR_AWS_REGION          — us-east-1
  ASAAR_CORS_ORIGINS_RAW    — https://asaar-platform.vercel.app
"""

from mangum import Mangum
from main import app

handler = Mangum(app, lifespan="off")
