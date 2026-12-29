"""The Movie Database, https://developer.themoviedb.org/reference"""
import datetime
import logging
import re
import urllib.parse

from ..media import MediaGenre, MediaMetadata
from ..utils.httpclient import HTTPError
from .base import MetadataBase

_LOGGER = logging.getLogger(__name__)

API_URL = "https://api.themoviedb.org/3"
IMAGE_URL = "https://image.tmdb.org/t/p/"
TIMEOUT_SECONDS = 10

# Movies and series do not have the same list of genres
GENRES = {
    28: (MediaGenre.action,),
    12: (MediaGenre.adventure,),
    16: (MediaGenre.animation,),
    35: (MediaGenre.comedy,),
    80: (MediaGenre.crime,),
    99: (MediaGenre.documentary,),
    18: (MediaGenre.drama,),
    10751: (MediaGenre.family,),
    14: (MediaGenre.fantasy,),
    36: (MediaGenre.history,),
    27: (MediaGenre.horror,),
    10402: (MediaGenre.music,),
    9648: (MediaGenre.mystery,),
    10749: (MediaGenre.romance,),
    878: (MediaGenre.scifi,),
    10770: (MediaGenre.telefilm,),
    53: (MediaGenre.thriller,),
    10752: (MediaGenre.war,),
    37: (MediaGenre.western,),
    10759: (MediaGenre.action, MediaGenre.adventure),
    10762: (MediaGenre.family,),                      # Kids
    10763: (MediaGenre.misc,),                        # News
    10764: (MediaGenre.misc,),                        # Reality
    10765: (MediaGenre.scifi, MediaGenre.fantasy),
    10766: (MediaGenre.drama,),                       # Soap
    10767: (MediaGenre.misc,),                        # Talk
    10768: (MediaGenre.war,),                         # War & Politics
}


def search_name(name: str, year) -> str:
    """Title as it is searched: without its year, and without the brackets the year was in.
    "The Fifth Element (1997)" must not be searched as "The Fifth Element ()"."""
    without_year = name.replace(str(year), "") if year else name
    without_year = re.sub(r"\(\s*\)|\[\s*\]", " ", without_year)
    return re.sub(r"\s+", " ", without_year).strip() or name.strip()  # "2012 (2012)": the year is the title


def parse_date(text) -> datetime.datetime | None:
    """"2021-09-15". None when unknown, TMDb then gives an empty text."""
    try:
        return datetime.datetime.strptime(text, "%Y-%m-%d")
    except (TypeError, ValueError):
        return None


def _words(title: str) -> set:
    return set(re.split(r"[:\- ]", title.lower()))


class MetadataTMDb(MetadataBase):
    def __init__(self, http_client, api_key, language, thumbnail_size="w500", backdrop_size="w1280"):
        """
        http_client: utils.httpclient.HTTPClient.
        thumbnail_size: w92, w154, w185, w342, w500, original
        backdrop_size: w300, w780, w1280, original
        """
        self.m_http_client = http_client
        self.m_api_key = api_key
        self.m_language = language
        self.m_thumbnail_size = thumbnail_size
        self.m_backdrop_size = backdrop_size

    def __get(self, path: str, **params) -> dict:
        query = urllib.parse.urlencode({"api_key": self.m_api_key, "language": self.m_language, **params})
        # Asked for each new media: not worth a line in the log
        answer = self.m_http_client.get_json(f"{API_URL}/{path}?{query}", timeout_seconds=TIMEOUT_SECONDS, log_level=logging.DEBUG)
        if not isinstance(answer, dict):
            raise HTTPError(f"unexpected answer of TMDb to {path}")
        return answer

    def __search(self, kind: str, name: str) -> list:
        """kind: "movie" or "tv"."""
        return self.__get(f"search/{kind}", query=name).get("results") or []

    def search(self, name, year=None, serie=False):
        """Raises HTTPError when TMDb does not answer."""
        kind, best = self.__find(name, year, serie)
        if best is None:
            return None

        # A serie has a "name" and a "first_air_date", a movie a "title" and a "release_date"
        metadata = MediaMetadata(title=best.get("title") or best.get("name") or "",
                                 rate=best.get("vote_average"),
                                 release_date=parse_date(best.get("release_date") or best.get("first_air_date")),
                                 description=best.get("overview"))
        if best.get("poster_path"):
            metadata.cover_url = IMAGE_URL + self.m_thumbnail_size + best["poster_path"]
        if best.get("backdrop_path"):
            metadata.backdrop_url = IMAGE_URL + self.m_backdrop_size + best["backdrop_path"]
        metadata.genres = list(dict.fromkeys(genre for genre_id in best.get("genre_ids") or [] for genre in GENRES.get(genre_id, ())))
        metadata.duration_s = self.__duration_s(kind, best.get("id"))
        return metadata

    def find_ratings(self, name, year=None, serie=False) -> dict:
        """The age ratings of a title: country -> list of ratings ({"FR": ["12"]}), empty when it is not found.
        Raises HTTPError when TMDb does not answer."""
        kind, best = self.__find(name, year, serie)
        if best is None:
            return {}
        if kind == "movie" and year:
            date = parse_date(best.get("release_date"))
            if date is None or abs(date.year - year) > 1:
                return {}  # Likely another movie: a wrong age is worse than none

        answer = self.__get(f"{kind}/{best['id']}/{'release_dates' if kind == 'movie' else 'content_ratings'}")
        ratings = {}
        for country in answer.get("results") or []:
            values = [release.get("certification") for release in country.get("release_dates") or []] if kind == "movie" else [country.get("rating")]
            ratings.setdefault(country.get("iso_3166_1"), []).extend(value for value in values if value)
        return ratings

    def __find(self, name, year, serie) -> tuple:
        """("movie" or "tv", the best result or None)."""
        if not name:
            return None, None

        name = search_name(name, year)
        kind = "tv" if serie else "movie"
        results = self.__search(kind, name)
        if not results and not serie:
            kind = "tv"
            results = self.__search(kind, name)
        return kind, self.__choose(results, name, year)

    @staticmethod
    def __choose(results: list, name: str, year):
        """The first result of that year, else the one whose title is the closest. None when there is no result."""
        if year:
            for result in results:
                date = parse_date(result.get("release_date") or result.get("first_air_date"))
                if date is not None and date.year == year:
                    return result

        def score(result) -> int:
            title_words = _words(result.get("title") or result.get("name") or "")
            return len(_words(name) & title_words) - len(title_words - _words(name))
        return max(results, key=score, default=None)

    def __duration_s(self, kind: str, media_id) -> int:
        """Duration in seconds, 0 when unknown. The search results do not hold it: one details request, without
        any extra part (append_to_response) so the answer stays small.
        A serie gives the usual duration of its episodes."""
        try:
            details = self.__get(f"{kind}/{media_id}")
            minutes = details.get("runtime") if kind == "movie" else next(iter(details.get("episode_run_time") or []), 0)
            return int(minutes or 0) * 60
        except (HTTPError, TypeError, ValueError) as e:
            _LOGGER.debug(f"TMDb: no duration for {kind} {media_id} ({type(e).__name__})")
            return 0
