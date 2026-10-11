import hashlib
import secrets
from datetime import timedelta

from pwdlib import PasswordHash
from redis import Redis
from sqlalchemy import delete, select

from supportops.domain.model import DomainError, Principal, Role, utcnow
from supportops.infrastructure.models import SessionRow, UserRow
from supportops.infrastructure.persistence import Database

passwords = PasswordHash.recommended()
dummy_hash = passwords.hash("invalid-credential-timing-padding")


class Unauthorized(DomainError):
    status = 401


class TooManyRequests(DomainError):
    status = 429


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_token(token: str) -> str:
    return token_hash("csrf:" + token)


class Auth:
    def __init__(self, db: Database):
        self.db = db
        self.redis = Redis.from_url(db.config.redis_url, socket_connect_timeout=2, socket_timeout=2)

    def login(self, email: str, password: str) -> tuple[str, Principal]:
        email = email.strip().lower()
        key = "supportops:login:" + token_hash(email)
        # Atomic fixed window; the expiry cannot be lost if a process crashes.
        attempts = self.redis.eval(
            "local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],60) end; return n",
            1,
            key,
        )
        if attempts > 10:
            raise TooManyRequests("Demasiados intentos; espera un minuto")
        with self.db.sessions() as session:
            user = session.scalar(select(UserRow).where(UserRow.email == email))
            valid = passwords.verify(password, user.password_hash if user else dummy_hash)
            if user is None or not valid:
                raise Unauthorized("Credenciales incorrectas")
            token = secrets.token_urlsafe(32)
            session.execute(delete(SessionRow).where(SessionRow.expires_at < utcnow()))
            session.add(
                SessionRow(
                    token_hash=token_hash(token),
                    user_id=user.id,
                    expires_at=utcnow() + timedelta(hours=self.db.config.session_hours),
                )
            )
            session.commit()
            self.redis.delete(key)
            return token, Principal(user.id, user.tenant_id, user.email, Role(user.role))

    def authenticate(self, token: str) -> Principal:
        if not token or len(token) > 128:
            raise Unauthorized("Inicia sesión")
        with self.db.sessions() as session:
            user = session.scalar(
                select(UserRow)
                .join(SessionRow, SessionRow.user_id == UserRow.id)
                .where(SessionRow.token_hash == token_hash(token), SessionRow.expires_at > utcnow())
            )
            if user is None:
                raise Unauthorized("La sesión ha caducado")
            return Principal(user.id, user.tenant_id, user.email, Role(user.role))

    def logout(self, token: str) -> None:
        with self.db.sessions() as session:
            session.execute(delete(SessionRow).where(SessionRow.token_hash == token_hash(token)))
            session.commit()
