"""
auth.py — JWT auth, password hashing, and FastAPI dependency helpers.

Roles:
  cbs_admin   — CBS team; can manage all tenants, switch between clients
  client_user — A single client's staff; scoped to their own tenant_id

JWT payload:
  { sub, role, name, tenant_ids, tenant_id (client_user only), exp }
"""

from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext

from config import get_settings
from db import get_user_by_email, get_tenant

pwd_context = CryptContext(schemes=["bcrypt", "sha256_crypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


# ── Password ──────────────────────────────────────────────────────────────────

def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


# ── JWT ───────────────────────────────────────────────────────────────────────

def create_access_token(data: dict) -> str:
    settings = get_settings()
    payload = data.copy()
    payload["exp"] = datetime.now(timezone.utc) + timedelta(
        minutes=settings.jwt_expire_minutes
    )
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict:
    settings = get_settings()
    try:
        return jwt.decode(
            token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
        )
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")


# ── FastAPI dependencies ──────────────────────────────────────────────────────

async def get_current_user(token: str = Depends(oauth2_scheme)) -> dict:
    """Inject decoded JWT payload as the current user."""
    return decode_token(token)


async def require_cbs_admin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "cbs_admin":
        raise HTTPException(status_code=403, detail="CBS admin access required")
    return user


# ── Tenant resolution ─────────────────────────────────────────────────────────

def resolve_tenant_id(user: dict, requested: Optional[str] = None) -> str:
    """
    Determine which tenant_id to use for a request:
    - cbs_admin: uses ?tenant_id= query param (required if they manage >1 tenant)
    - client_user: always their own tenant_id from JWT
    """
    if user.get("role") == "cbs_admin":
        if requested:
            return requested
        ids = user.get("tenant_ids", [])
        if ids:
            return ids[0]
        raise HTTPException(400, "tenant_id query param required")
    else:
        return user.get("tenant_id") or user.get("tenant_ids", [""])[0]
