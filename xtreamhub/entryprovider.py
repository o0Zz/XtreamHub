import threading

from xtreamcodeserver.providers.inmemory.entry_provider import XTreamCodeEntryMemoryProvider


class UserEntryProvider(XTreamCodeEntryMemoryProvider):
    """The catalog of the server: complete for most users, limited to some groups for the others.

    One catalog exists per distinct set of groups, not per user. This object itself holds the complete one.
    """

    def __init__(self):
        XTreamCodeEntryMemoryProvider.__init__(self)
        self.m_users_lock = threading.Lock()
        self.m_restrictions = {}  # username -> frozenset of group names, only the users that do not see everything
        self.m_catalogs = {}      # frozenset of group names -> XTreamCodeEntryMemoryProvider

    def set_users(self, users) -> None:
        """users: CredentialConfig of every account."""
        restrictions = {user.username: frozenset(user.groups) for user in users if user.groups is not None}
        with self.m_users_lock:
            self.m_restrictions = restrictions

    def get_restrictions(self) -> set:
        """The sets of groups a catalog is needed for."""
        with self.m_users_lock:
            return set(self.m_restrictions.values())

    def set_restricted_catalogs(self, catalogs: dict) -> None:
        """catalogs: frozenset of group names -> categories by id."""
        providers = {}
        for names, categories in catalogs.items():
            providers[names] = XTreamCodeEntryMemoryProvider()
            providers[names].set_categories(categories)
        with self.m_users_lock:
            self.m_catalogs = providers

    def for_user(self, username):
        with self.m_users_lock:
            restriction = self.m_restrictions.get(username)
            if restriction is None:
                return self
            # Not published yet: such a user sees nothing rather than everything
            return self.m_catalogs.get(restriction) or XTreamCodeEntryMemoryProvider()
