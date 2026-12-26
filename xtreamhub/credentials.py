import threading

from xtreamcodeserver.providers.inmemory.credentials_provider import XTreamCodeCredentialsMemoryProvider

from xtreamcodeserver import XTreamCodeCredentials


class ExpiringCredentialsProvider(XTreamCodeCredentialsMemoryProvider):
    """Reports to the clients the expiration date of the upstream IPTV subscription instead of a local one."""

    def __init__(self):
        XTreamCodeCredentialsMemoryProvider.__init__(self)
        self.m_expiration_lock = threading.Lock()
        self.m_expiration_date = None

    def set_expiration_date(self, expiration_date) -> None:
        with self.m_expiration_lock:
            self.m_expiration_date = expiration_date

    def get_credentials(self, username: str, password: str) -> XTreamCodeCredentials:
        credentials = XTreamCodeCredentialsMemoryProvider.get_credentials(self, username, password)
        if credentials:
            with self.m_expiration_lock:
                credentials.set_expiration_date(self.m_expiration_date)

        return credentials
