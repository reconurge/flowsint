import ipaddress
import os
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from flowsint_core.core.auth import ALGORITHM, AUTH_SECRET
from flowsint_core.core.models import Profile
from flowsint_core.core.postgre_db import get_db
from flowsint_core.core.services import create_auth_service

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token", auto_error=False)

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def auth_proxy_header() -> str | None:
    return os.getenv("AUTH_PROXY_HEADER") or None


def auth_proxy_logout_url() -> str | None:
    return os.getenv("AUTH_PROXY_LOGOUT_URL") or None


def _from_trusted_peer(request: Request) -> bool:
    networks = [
        ipaddress.ip_network(network.strip())
        for network in os.getenv("AUTH_PROXY_TRUSTED_NETWORKS", "").split(",")
        if network.strip()
    ]
    if not networks:
        return True
    try:
        peer = ipaddress.ip_address(request.client.host if request.client else "")
    except ValueError:
        return False
    return any(peer in network for network in networks)


def _same_origin(request: Request) -> bool:
    site = request.headers.get("sec-fetch-site")
    if site is not None:
        return site in ("same-origin", "none")
    # Browsers send no Fetch Metadata over plain HTTP, but they send Origin.
    # The nginx of the app image drops the port from Host: compare host names.
    origin = request.headers.get("origin")
    if origin is None:
        return True
    return urlsplit(origin).hostname == request.url.hostname


def _user_from_proxy(request: Request, header: str, db: Session) -> Profile:
    if not _from_trusted_peer(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Request did not come from a trusted proxy",
        )
    email = request.headers.get(header, "").strip()
    if not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Missing {header} header",
        )
    # The proxy's session cookie authenticates every request, so a
    # cross-site form could act as the user: refuse unsafe cross-site calls.
    if request.method not in SAFE_METHODS and not _same_origin(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cross-site request refused",
        )
    return create_auth_service(db).get_or_create(email)


def get_current_user(
    request: Request,
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> Profile:
    header = auth_proxy_header()
    if header:
        return _user_from_proxy(request, header, db)

    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if token is None:
        raise credentials_exception
    try:
        payload = jwt.decode(token, AUTH_SECRET, algorithms=[ALGORITHM])
        email: str = payload.get("sub")
        if email is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception
    user = db.query(Profile).filter(Profile.email == email).first()
    if user is None:
        raise credentials_exception
    return user


def require_password_login() -> None:
    if auth_proxy_header():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
