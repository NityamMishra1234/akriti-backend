"""Auth API.

POST /auth/register        -> create user (email must be unique)
POST /auth/login           -> verify password, return JWT
POST /auth/forgot-password -> issue a short-lived reset token
POST /auth/reset-password  -> set new password using that token
GET  /auth/me              -> who am I? (requires Bearer token)
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pymongo.errors import DuplicateKeyError

from app.core.database import get_db
from app.core.security import (
    create_access_token,
    create_reset_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.auth import (
    ForgotPasswordIn, 
    LoginIn,
    RegisterIn,
    ResetPasswordIn,
    TokenOut,
    UserOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])
bearer = HTTPBearer()


# --------------------------------------------------------------- register

@router.post("/register", response_model=UserOut, status_code=201)
async def register(body: RegisterIn):
    db = get_db()
    user = {
        "name": body.name,
        "email": body.email.lower(),
        "password_hash": hash_password(body.password),
        "created_at": datetime.now(timezone.utc),
    }
    print(f"user payload {user}" )
    try:
        await db.users.insert_one(user)
    except DuplicateKeyError:
        # thanks to the unique index on email in database.py
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    return UserOut(name=user["name"], email=user["email"])


# ------------------------------------------------------------------ login

@router.post("/login", response_model=TokenOut)
async def login(body: LoginIn):
    db = get_db()
    user = await db.users.find_one({"email": body.email.lower()})
    # Same error for 'no user' and 'wrong password' -> don't leak which emails exist
    if not user or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    return TokenOut(access_token=create_access_token(user["email"]))


# -------------------------------------------------------- forgot password

@router.post("/forgot-password")
async def forgot_password(body: ForgotPasswordIn):
    db = get_db()
    user = await db.users.find_one({"email": body.email.lower()})
    if user:
        token = create_reset_token(user["email"])
        # TODO (Step 2): email this token as a link. For learning, we log it.
        print(f"[DEV] Password reset token for {user['email']}: {token}")
    # Always return the same message -> don't reveal whether the email exists
    return {"message": "If that email exists, a reset link has been sent."}


@router.post("/reset-password")
async def reset_password(body: ResetPasswordIn):
    email = decode_token(body.token, expected_type="reset")
    if not email:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid or expired reset token")
    db = get_db()
    result = await db.users.update_one(
        {"email": email},
        {"$set": {"password_hash": hash_password(body.new_password)}},
    )
    if result.matched_count == 0:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return {"message": "Password updated. You can log in now."}


# ------------------------------------------------------- protected route

async def get_current_user(creds: HTTPAuthorizationCredentials = Depends(bearer)) -> dict:
    """Dependency: put this on ANY route you want to protect."""
    email = decode_token(creds.credentials, expected_type="access")
    if not email:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    user = await get_db().users.find_one({"email": email})
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User no longer exists")
    return user


@router.get("/me", response_model=UserOut)
async def me(user: dict = Depends(get_current_user)):
    return UserOut(name=user["name"], email=user["email"])