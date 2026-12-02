from fastapi import APIRouter, HTTPException, Depends
from models import LoginRequest, TokenResponse
from auth import verify_password, create_access_token, get_current_user
from db import get_user_by_email

router = APIRouter()


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest):
    user = get_user_by_email(body.email)
    if not user or not verify_password(body.password, user.get("password_hash", "")):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not user.get("active", True):
        raise HTTPException(status_code=403, detail="Account is disabled")

    ids = user.get("tenant_ids", [])
    token_data = {
        "sub":        user["email"],
        "role":       user["role"],
        "name":       user.get("name", ""),
        "tenant_ids": ids,
    }
    if user["role"] == "client_user":
        token_data["tenant_id"] = ids[0] if ids else ""

    return TokenResponse(
        access_token=create_access_token(token_data),
        user={
            "email":      user["email"],
            "name":       user.get("name", ""),
            "role":       user["role"],
            "tenant_ids": ids,
        },
    )


@router.get("/me")
def me(user: dict = Depends(get_current_user)):
    return user
