from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from vagexa.api.deps import COOKIE, DB, request_id_of, require_principal
from vagexa.api.errors import Problem
from vagexa.application import auth_service
from vagexa.config import Settings

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginIn(BaseModel):
    """Web sign-in uses username. Bravo Studio's default variable is email; either is accepted."""

    username: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=64)
    password: str = Field(min_length=1, max_length=200)

    def account_name(self) -> str:
        name = (self.username or self.email or "").strip()
        if not name:
            raise ValueError("username or email is required")
        return name


def _client_ip(request: Request) -> str | None:
    if request.client is None:
        return None
    return request.client.host


@router.post("/login")
def login(
    body: LoginIn,
    request: Request,
    response: Response,
    db: Session = DB,
) -> dict[str, object]:
    settings: Settings = request.app.state.settings
    try:
        account_name = body.account_name()
    except ValueError as exc:
        raise Problem(422, "invalid", "Invalid request", "A username or email is required.") from exc
    token, csrf, principal = auth_service.login(
        db,
        username=account_name,
        password=body.password,
        request_id=request_id_of(request),
        user_agent=request.headers.get("user-agent"),
        client_ip=_client_ip(request),
        presented_token=request.cookies.get(COOKIE),
    )
    response.set_cookie(
        key=COOKIE,
        value=token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=auth_service.SESSION_HOURS * 3600,
        path="/",
    )
    payload: dict[str, object] = {
        "user": {
            "id": str(principal.id),
            "username": principal.username,
            "display_name": principal.display_name,
        },
        "roles": principal.roles,
        "permissions": sorted(principal.permissions),
        "data_mode": settings.data_mode,
        "csrf_token": csrf,
    }
    # Bravo Studio reads accessToken. The web app signs in with username and
    # keeps the session only in the HttpOnly cookie.
    if body.email and not body.username:
        payload["accessToken"] = token
    return payload


@router.get("/user")
def bravo_user(request: Request, db: Session = DB) -> dict[str, str]:
    """User info for Bravo Studio custom authentication. The web app uses /me."""
    principal = require_principal(request, db)
    return {
        "id": str(principal.id),
        "name": principal.display_name,
        "email": principal.username,
    }


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = DB) -> None:
    require_principal(request, db)
    cookie_token = request.cookies.get(COOKIE)
    header = request.headers.get("authorization") or ""
    bearer_token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    request_id = request_id_of(request)
    if cookie_token:
        auth_service.logout(db, cookie_token, request_id)
    if bearer_token and bearer_token != cookie_token:
        auth_service.logout(db, bearer_token, request_id)
    response.delete_cookie(COOKIE, path="/")


@router.get("/me")
def me(request: Request, db: Session = DB) -> dict[str, object]:
    principal = require_principal(request, db)
    settings: Settings = request.app.state.settings
    csrf = auth_service.issue_csrf(db, principal)
    return {
        "user": {
            "id": str(principal.id),
            "username": principal.username,
            "display_name": principal.display_name,
        },
        "roles": principal.roles,
        "permissions": sorted(principal.permissions),
        "data_mode": settings.data_mode,
        "csrf_token": csrf,
    }


class PasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=8, max_length=200)


@router.post("/password")
def password(
    body: PasswordIn,
    request: Request,
    response: Response,
    db: Session = DB,
) -> dict[str, str]:
    principal = require_principal(request, db)
    settings: Settings = request.app.state.settings
    token, csrf = auth_service.change_password(
        db,
        principal=principal,
        current_password=body.current_password,
        new_password=body.new_password,
        request_id=request_id_of(request),
    )
    response.set_cookie(
        key=COOKIE,
        value=token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=auth_service.SESSION_HOURS * 3600,
        path="/",
    )
    return {"status": "changed", "csrf_token": csrf}
