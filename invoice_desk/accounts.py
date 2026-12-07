import base64
import hashlib
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from .cloud import CloudError


ACCESS = "desk_access"
REFRESH = "desk_refresh"
VERIFIER = "desk_oauth_verifier"


class EmailRequest(BaseModel):
    email: str = Field(max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class EmailCode(EmailRequest):
    code: str = Field(pattern=r"^\d{6,8}$")


def accounts(cloud, origin, google_enabled, email_enabled):
    router = APIRouter(prefix="/api/auth")
    secure = origin.startswith("https://")

    def cookie(response, name, value, age, path="/"):
        response.set_cookie(name, value, max_age=age, httponly=True, secure=secure, samesite="lax", path=path)

    def session(response, data):
        cookie(response, ACCESS, data["access_token"], min(int(data["expires_in"]), 3600))
        cookie(response, REFRESH, data["refresh_token"], 30 * 86400, "/api/auth")
        response.headers["Cache-Control"] = "no-store"
        return response

    def current_user(request: Request):
        access = request.cookies.get(ACCESS)
        if not access:
            raise HTTPException(401, "Sign in to open your invoices.")
        try:
            user = cloud.auth("GET", "user", token=access)
        except CloudError as exc:
            if exc.status in (401, 403):
                raise HTTPException(401, "Your sign-in expired.") from exc
            raise
        if not user.get("id") or user.get("is_anonymous"):
            raise HTTPException(401, "A verified account is required.")
        return user

    @router.get("/me")
    def me(request: Request):
        return {"email": current_user(request).get("email")}

    @router.post("/email")
    def email(payload: EmailRequest):
        if not email_enabled:
            raise HTTPException(503, "Email sign-in is awaiting sender setup.")
        try:
            cloud.auth("POST", "otp", json={"email": payload.email, "create_user": True})
        except CloudError as exc:
            raise HTTPException(429 if exc.status == 429 else 503, "Could not send a sign-in code. Try again shortly.") from exc
        return {"sent": True}

    @router.post("/verify")
    def verify(payload: EmailCode):
        if not email_enabled:
            raise HTTPException(503, "Email sign-in is awaiting sender setup.")
        try:
            data = cloud.auth("POST", "verify", json={"type": "email", "email": payload.email, "token": payload.code})
        except CloudError as exc:
            raise HTTPException(429 if exc.status == 429 else 400, "That code expired or was incorrect.") from exc
        return session(JSONResponse({"signed_in": True}), data)

    @router.get("/google")
    def google():
        if not google_enabled:
            return RedirectResponse("/login?error=google_setup", status_code=303)
        verifier = secrets.token_urlsafe(48)
        digest = hashlib.sha256(verifier.encode()).digest()
        challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
        query = urlencode({"provider": "google", "redirect_to": origin + "/api/auth/callback",
                           "code_challenge_method": "s256", "code_challenge": challenge})
        response = RedirectResponse(cloud.url + "/auth/v1/authorize?" + query, status_code=303)
        cookie(response, VERIFIER, verifier, 600, "/api/auth/callback")
        return response

    @router.get("/callback")
    def callback(request: Request, code: str = ""):
        verifier = request.cookies.get(VERIFIER)
        response = RedirectResponse("/login?error=google_failed", status_code=303)
        if verifier and code:
            try:
                data = cloud.auth("POST", "token?grant_type=pkce", json={"auth_code": code, "code_verifier": verifier})
                response = session(RedirectResponse("/", status_code=303), data)
            except (CloudError, httpx.RequestError):
                pass
        response.delete_cookie(VERIFIER, path="/api/auth/callback", secure=secure)
        return response

    @router.post("/refresh")
    def refresh(request: Request):
        token = request.cookies.get(REFRESH)
        if not token:
            raise HTTPException(401, "Sign in again.")
        try:
            data = cloud.auth("POST", "token?grant_type=refresh_token", json={"refresh_token": token})
        except CloudError as exc:
            raise HTTPException(401, "Sign in again.") from exc
        return session(JSONResponse({"signed_in": True}), data)

    @router.post("/logout")
    def log_out(request: Request):
        token = request.cookies.get(ACCESS)
        try:
            if not token and request.cookies.get(REFRESH):
                data = cloud.auth("POST", "token?grant_type=refresh_token",
                                  json={"refresh_token": request.cookies[REFRESH]})
                token = data["access_token"]
            if token:
                cloud.auth("POST", "logout?scope=local", token=token)
        except (CloudError, httpx.RequestError):
            pass
        response = JSONResponse({"signed_in": False})
        response.delete_cookie(ACCESS, secure=secure)
        response.delete_cookie(REFRESH, path="/api/auth", secure=secure)
        return response

    return router, current_user
