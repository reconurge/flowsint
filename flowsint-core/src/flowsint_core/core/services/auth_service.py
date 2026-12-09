"""
Authentication service for user login and registration.
"""

import secrets
from typing import Any, Dict

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import create_access_token, get_password_hash, verify_password
from ..models import Profile
from ..repositories import ProfileRepository
from .base import BaseService
from .exceptions import AuthenticationError, ConflictError, DatabaseError


class AuthService(BaseService):
    """
    Service for user authentication and registration.
    """

    def __init__(self, db: Session, profile_repo: ProfileRepository, **kwargs: Any):
        super().__init__(db, **kwargs)
        self._profile_repo = profile_repo

    def authenticate(self, email: str, password: str) -> Dict[str, Any]:
        user = self._profile_repo.get_by_email(email)

        if not user or not verify_password(password, user.hashed_password):
            raise AuthenticationError("Incorrect email or password")

        access_token = create_access_token(data={"sub": user.email})

        return {
            "access_token": access_token,
            "token_type": "bearer",
            "user": {
                "id": str(user.id),
                "email": user.email,
                "username": user.email.split("@")[0],
                "first_name": user.first_name,
                "last_name": user.last_name,
                "avatar_url": user.avatar_url,
            },
        }

    def register(self, email: str, password: str) -> Dict[str, Any]:
        existing_user = self._profile_repo.get_by_email(email)

        if existing_user:
            raise ConflictError("Email already registered")

        hashed_password = get_password_hash(password)
        new_user = Profile(email=email, hashed_password=hashed_password)

        try:
            self._profile_repo.add(new_user)
            self._commit()
            self._refresh(new_user)

            return {
                "message": "User registered successfully",
                "email": new_user.email,
            }
        except IntegrityError:
            self._rollback()
            raise ConflictError("Email already registered")

    def get_or_create(self, email: str) -> Profile:
        user = self._profile_repo.get_by_email(email)
        if user:
            return user

        # The proxy signs this user in; a random password keeps /token closed to them.
        new_user = Profile(
            email=email, hashed_password=get_password_hash(secrets.token_urlsafe(32))
        )
        try:
            self._profile_repo.add(new_user)
            self._commit()
        except DatabaseError:
            # A concurrent first request of the same user created it.
            user = self._profile_repo.get_by_email(email)
            if user is None:
                raise
            return user
        self._refresh(new_user)
        return new_user


def create_auth_service(db: Session) -> AuthService:
    return AuthService(
        db=db,
        profile_repo=ProfileRepository(db),
    )
