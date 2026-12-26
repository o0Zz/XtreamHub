import secrets
import threading
import time

SESSION_SECONDS = 7 * 24 * 3600
MAX_SESSIONS = 100


class Sessions:
    """Logins to the web administration, in memory: a restart asks to log in again."""

    def __init__(self, clock=time.monotonic):
        self.m_clock = clock
        self.m_lock = threading.Lock()
        self.m_sessions = {}  # token -> (username, expires)

    def create(self, username: str) -> str:
        token = secrets.token_urlsafe(32)
        with self.m_lock:
            now = self.m_clock()
            self.m_sessions = {key: session for key, session in self.m_sessions.items() if session[1] > now}
            while len(self.m_sessions) >= MAX_SESSIONS:
                self.m_sessions.pop(next(iter(self.m_sessions)))  # Oldest first
            self.m_sessions[token] = (username, now + SESSION_SECONDS)
        return token

    def get_username(self, token: str | None) -> str | None:
        with self.m_lock:
            session = self.m_sessions.get(token)
            return session[0] if session is not None and session[1] > self.m_clock() else None

    def delete_user(self, username: str) -> None:
        """Log this user out of every browser."""
        with self.m_lock:
            self.m_sessions = {token: session for token, session in self.m_sessions.items() if session[0] != username}

    def delete(self, token: str | None) -> None:
        with self.m_lock:
            self.m_sessions.pop(token, None)
