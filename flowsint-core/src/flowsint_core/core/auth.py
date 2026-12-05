import os
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from jose import jwt
from passlib.context import CryptContext

# Load environment variables first
load_dotenv()

# Get AUTH_SECRET after loading environment variables
AUTH_SECRET = os.getenv("AUTH_SECRET")
if not AUTH_SECRET:
    raise ValueError(
        "AUTH_SECRET environment variable is not set. Please set it in your .env file."
    )
# Shipped in .env.example until 1.2.13: anyone can sign tokens with it.
if AUTH_SECRET == "superscretchangeitplz":
    raise ValueError(
        "AUTH_SECRET is the public example value. Replace it in your .env file "
        "with your own secret, for example the output of: openssl rand -hex 32"
    )
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 60

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return bool(pwd_context.verify(plain_password, hashed_password))


def get_password_hash(password: str) -> str:
    return str(pwd_context.hash(password))


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    encoded_jwt: str = jwt.encode(to_encode, AUTH_SECRET, algorithm=ALGORITHM)
    return encoded_jwt
