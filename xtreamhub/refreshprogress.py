"""Progress of a refresh of every media provider, as the text of a LiveMessageStream."""
import time

from .livemessage import MessageSession


class RefreshProgress(MessageSession):
    """Started when the refresh is requested: a provider is done once a refresh started after that ends.

    providers: the media providers (get_name(), get_media_list(), get_last_refresh_attempt()).
    """

    def __init__(self, providers, clock=time.monotonic):
        self.m_providers = list(providers)
        self.m_clock = clock
        self.m_requested = clock()
        self.m_done_at = None

    def __attempt(self, provider):
        """The refresh of `provider` that answers this request, None while it is not over."""
        attempt = provider.get_last_refresh_attempt()
        return attempt if attempt is not None and attempt.started >= self.m_requested else None

    def is_done(self) -> bool:
        return all(self.__attempt(provider) is not None for provider in self.m_providers)

    def text(self) -> str:
        lines = []
        failed = 0
        for provider in self.m_providers:
            attempt = self.__attempt(provider)
            if attempt is None:
                state = "in progress..."
            elif attempt.ok:
                state = f"done, {len(provider.get_media_list())} media"
            else:
                state = "failed, previous media kept"
                failed += 1
            lines.append(f"{provider.get_name()}: {state}")

        if self.m_done_at is None and self.is_done():
            self.m_done_at = self.m_clock()  # The duration shown stops growing once everything is done
        elapsed = int((self.m_done_at or self.m_clock()) - self.m_requested)
        if self.m_done_at is None:
            title = f"Refreshing the library... {elapsed} s"
        elif failed:
            title = f"Refresh completed in {elapsed} s, {failed} failed"
        else:
            title = f"Refresh completed in {elapsed} s"
        return "\n".join([title, "", *lines])
