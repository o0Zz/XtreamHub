import enum
import re
from abc import ABC, abstractmethod


class OrderType(enum.Enum):
    Asc = 1
    Desc = 2
    Custom = 3   # Custom order given by a list of regular expressions (OrderName only)


class OrderBase(ABC):
    """Sorts media. Sorting is stable: media that compare equal keep the order they came in."""

    def __init__(self, order_type=OrderType.Asc, custom_list=None):
        self.m_order_type = order_type
        self.m_custom_list = list(custom_list or [])

    @abstractmethod
    def _key(self, media):
        """Value the media are sorted by."""

    def order(self, medias) -> list:
        return sorted(medias, key=self._key, reverse=(self.m_order_type == OrderType.Desc))


class OrderName(OrderBase):
    """By file name. With OrderType.Custom: media matching the first expression of the list come first, then the
    second, ... and the ones matching nothing come last. Inside a rank the incoming order is kept."""

    def __init__(self, order_type=OrderType.Asc, custom_list=None):
        OrderBase.__init__(self, order_type, custom_list)
        self.m_patterns = [re.compile(pattern, re.IGNORECASE) for pattern in self.m_custom_list]

    def _key(self, media):
        return media.get_metadata().filename

    def __rank(self, media) -> int:
        filename = media.get_metadata().filename
        return next((rank for rank, pattern in enumerate(self.m_patterns) if pattern.search(filename)), len(self.m_patterns))

    def order(self, medias) -> list:
        if self.m_order_type == OrderType.Custom:
            return sorted(medias, key=self.__rank)
        return OrderBase.order(self, medias)


class OrderRate(OrderBase):
    def _key(self, media):
        return media.get_metadata().rate


class OrderYear(OrderBase):
    def _key(self, media):
        return media.get_metadata().year
