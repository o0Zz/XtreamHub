import datetime
import threading

from xtreamcodeserver.providers.inmemory.credentials_provider import XTreamCodeCredentialsMemoryProvider

from xtreamcodeserver import XTreamCodeCredentials


class ExpiringCredentialsProvider(XTreamCodeCredentialsMemoryProvider):
    """The accounts of the players.

    An account is refused once disabled or after its own expiration date. The date reported to the player is the
    earliest of its own and of the upstream IPTV subscription; the end of the subscription refuses nobody.
    """

    def __init__(self, timezone: datetime.timezone = datetime.UTC, now=lambda: datetime.datetime.now(datetime.UTC)):
        XTreamCodeCredentialsMemoryProvider.__init__(self)
        self.m_timezone = timezone
        self.m_now = now
        self.m_users_lock = threading.Lock()
        self.m_users = {}  # username -> CredentialConfig
        self.m_expiration_date = None

    def set_expiration_date(self, expiration_date) -> None:
        """End of the upstream subscription."""
        with self.m_users_lock:
            self.m_expiration_date = expiration_date

    def set_users(self, users) -> None:
        """users: CredentialConfig of every account, replaces the previous ones."""
        with self.m_users_lock:
            removed = set(self.m_users) - {user.username for user in users}
            self.m_users = {user.username: user for user in users}
            for user in users:
                self.add_or_update_credentials(XTreamCodeCredentials(user.username, user.password, max_connections=user.max_connections,
                                                                     deactivate_on_expiration=False))
            for username in removed:
                self.remove_credentials(username)

    def __end_of(self, user) -> datetime.datetime | None:
        """The account works until the end of its expiration day."""
        if user.expiration_date is None:
            return None
        return datetime.datetime.combine(user.expiration_date, datetime.time.max, tzinfo=self.m_timezone)

    def is_enabled(self, user) -> bool:
        end = self.__end_of(user)
        return user.enable and (end is None or self.m_now() <= end)

    def get_credentials(self, username: str, password: str) -> XTreamCodeCredentials:
        credentials = XTreamCodeCredentialsMemoryProvider.get_credentials(self, username, password)
        if credentials:
            with self.m_users_lock:
                user = self.m_users.get(username)
                if user is None:
                    return None  # Removed meanwhile
                dates = [date for date in (self.m_expiration_date, self.__end_of(user)) if date is not None]
                credentials.set_expiration_date(min(dates) if dates else None)
                credentials.set_active(self.is_enabled(user))

        return credentials
