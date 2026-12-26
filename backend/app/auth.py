import hashlib, hmac, logging, os, secrets, time
import jwt
from .db import Session, User

SECRET = os.getenv("SECRET_KEY", "")
if len(SECRET) < 32:
    if os.getenv("DATABASE_URL", "").startswith("postgres"):
        raise RuntimeError("Set SECRET_KEY (32+ characters) in production")
    logging.warning("SECRET_KEY not set: using a random one; tokens will not survive a restart")
    SECRET = secrets.token_hex(32)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    return salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def check_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split(":")
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()
        return hmac.compare_digest(actual, digest)
    except ValueError:
        return False


def make_token(user_id: int) -> str:
    return jwt.encode({"sub": str(user_id), "exp": int(time.time()) + 30 * 86400}, SECRET, algorithm="HS256")


def user_id_from_header(header: str | None) -> int | None:
    scheme, _, token = (header or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    try:
        uid = int(jwt.decode(token, SECRET, algorithms=["HS256"], options={"require": ["exp", "sub"]})["sub"])
    except (jwt.PyJWTError, ValueError):
        return None
    with Session() as db:
        return uid if db.get(User, uid) else None
