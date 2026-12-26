from abc import ABC, abstractmethod


class GroupBase(ABC):
    """A named selection of the media of some providers, published as one or several categories.

    Threading: refresh() is only called by the application event loop, get_media_list() by anyone.
    """

    def __init__(self, name, category_name, media_providers):
        self.m_name = name
        self.m_category_name = category_name
        self.m_media_providers = list(media_providers)

    def get_name(self):
        return self.m_name

    def get_category_name(self):
        """Category every media of the group is published in. None: each media keeps its own category."""
        return self.m_category_name

    def has_media_provider(self, media_provider) -> bool:
        return media_provider in self.m_media_providers

    def start(self) -> None:  # noqa: B027 (optional hook)
        pass

    def stop(self) -> None:  # noqa: B027 (optional hook)
        pass

    @abstractmethod
    def refresh(self) -> None:
        """Rebuild the selection from the current media of the providers. Must not block on the network."""

    @abstractmethod
    def get_media_list(self) -> list:
        """Media to publish, in publication order."""

    def dump(self) -> None:
        for media in self.get_media_list():
            media.dump()
