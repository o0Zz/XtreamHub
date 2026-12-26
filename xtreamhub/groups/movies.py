import logging

from ..filters import matches_all
from ..utils.stopwatch import Stopwatch
from .base import GroupBase

_LOGGER = logging.getLogger(__name__)


class MovieGroup(GroupBase):
    """Every media of the providers that passes the filters (movies, series or live), ordered."""

    def __init__(self, media_providers, group_name, category_name, order, filters):
        GroupBase.__init__(self, group_name, category_name, media_providers)
        self.m_order = order
        self.m_filters = filters
        self.m_media_list = []

    def refresh(self) -> None:
        watch = Stopwatch()
        media_list = [media for provider in self.m_media_providers for media in provider.get_media_list() if matches_all(self.m_filters, media)]

        if self.m_order is not None:
            media_list = self.m_order.order(media_list)

        _LOGGER.info(f"{self.m_name}: {len(media_list)} media available (filtered and ordered in {watch})")
        self.m_media_list = media_list  # Swapped in one assignment: readers see the old or the new list, never a partial one

    def get_media_list(self) -> list:
        return self.m_media_list
