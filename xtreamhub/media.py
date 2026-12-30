import dataclasses
import datetime
import enum
import logging
from dataclasses import dataclass, field

from .utils.filenameparser import FileNameParser

_LOGGER = logging.getLogger(__name__)


class MediaGenre(enum.StrEnum):
    """Genres, whatever the source of the metadata calls them. A member is equal to its text ("sci-fi")."""
    action = "action"
    adventure = "adventure"
    animation = "animation"
    biography = "biography"
    comedy = "comedy"
    crime = "crime"
    drama = "drama"
    family = "family"
    fantasy = "fantasy"
    history = "history"
    horror = "horror"
    music = "music"
    mystery = "mystery"
    romance = "romance"
    scifi = "sci-fi"
    sport = "sport"
    thriller = "thriller"
    war = "war"
    western = "western"
    documentary = "documentary"
    telefilm = "telefilm"
    misc = "misc"


class MediaType(enum.Enum):
    """The value is the name used in the configuration (filter_type)."""
    Unknown = "unknown"
    Live = "live"
    Movie = "movie"
    Serie = "serie"


class MediaBase:
    """Something that can be played: a stream, what it is, and what is known about it."""

    def __init__(self, stream, type=MediaType.Unknown, metadata=None):
        self.m_type = type
        self.m_stream = stream
        self.m_metadata = metadata

    def __repr__(self):
        return self.m_metadata.title

    def update_metadata(self, metadata) -> None:
        """Fill what is not known yet with `metadata` (see MediaMetadata.update)."""
        self.m_metadata.update(metadata)

    def get_metadata(self):
        return self.m_metadata

    def get_type(self) -> MediaType:
        return self.m_type

    def get_stream(self):
        return self.m_stream

    def get_uri(self) -> str:
        return self.m_stream.get_uri()

    def dump(self) -> None:
        metadata = self.m_metadata
        _LOGGER.info("%30.30s: %35s -> Year: %d  Rate: %f  (%s)" % (metadata.filename, metadata.title, metadata.year, metadata.rate, ", ".join(metadata.genres)))


def parse_rate(rate) -> float:
    """Sources give the rate as a number, a text ("7.5", "7,5"), nothing or an empty text."""
    if rate is None or rate == "":
        return 0.0
    if isinstance(rate, str):
        return float(rate.replace(",", "."))
    return float(rate)


@dataclass
class MediaMetadata:
    """What is known about a media. Every field has an "unknown" value that is false (None, "", 0, [])."""
    filename: str = ""
    title: str = ""                    # Defaults to the file name
    cover_url: str | None = None
    category: str | None = None
    season: int | None = None
    episode: int | None = None
    episode_title: str | None = None
    backdrop_url: str | None = None
    rate: float = 0.0                  # Out of 10
    genres: list = field(default_factory=list)   # MediaGenre values
    description: str | None = None
    extension: str = ""                # Defaults to the extension of the file name. With or without the leading dot.
    added_timestamp: float = 0
    epg_channel_id: str | None = None
    release_date: datetime.datetime | None = None
    duration_s: int = 0
    director: str = ""
    actors: list = field(default_factory=list)
    age: str = ""                      # Minimum age advised: "0", "6", "12"...

    def __post_init__(self):
        self.title = (self.title or "").strip() or self.filename
        self.rate = parse_rate(self.rate)
        self.set_extension(self.extension)

    @staticmethod
    def from_dict(values: dict) -> "MediaMetadata":
        """Inverse of to_dict(). Unknown keys are ignored and missing ones get their default value,
        so a cache written by another version can still be read."""
        names = {f.name for f in dataclasses.fields(MediaMetadata)}
        metadata = MediaMetadata(**{key: value for key, value in values.items() if key in names})
        if metadata.release_date:
            metadata.release_date = datetime.datetime.fromisoformat(metadata.release_date)
        return metadata

    def to_dict(self) -> dict:
        """Values that JSON can hold."""
        values = dataclasses.asdict(self)
        values["release_date"] = self.release_date.isoformat() if self.release_date else None
        values["genres"] = [str(genre) for genre in self.genres]  # Plain texts: the cache must not depend on our classes
        return values

    def update(self, other: "MediaMetadata") -> None:
        """Fill the unknown fields with the ones `other` knows. A known field is never replaced,
        but a release date made from the year of a name (January 1st) by the full date of the same year."""
        if self.release_date and other.year == self.year and (self.release_date.month, self.release_date.day) == (1, 1):
            self.release_date = other.release_date
        for f in dataclasses.fields(self):
            value = getattr(other, f.name)
            if value and not getattr(self, f.name):
                setattr(self, f.name, value)

    @property
    def year(self) -> int:
        """Year of release, 0 when unknown."""
        return self.release_date.year if self.release_date else 0

    @property
    def genres_str(self) -> list:
        """Genres as they are displayed: "Sci-fi"."""
        return [str(genre).capitalize() for genre in self.genres]

    def is_serie(self) -> bool:
        return self.season is not None and self.episode is not None

    # Setters for the fields whose sources give loose values

    def set_title(self, title) -> None:
        """Ignores None, removes surrounding spaces."""
        if title is not None:
            self.title = title.strip()

    def set_rate(self, rate) -> None:
        """See parse_rate(). Raises ValueError when the text is not a number."""
        self.rate = parse_rate(rate)

    def set_extension(self, extension) -> None:
        """Falls back on the extension of the file name when `extension` is empty."""
        self.extension = extension or FileNameParser.splitext(self.filename)[1]
