import datetime
import logging
import re

from tmdbv3api import TV, Movie, TMDb

from ..media import MediaGenre, MediaMetadata
from .base import MetadataBase

_LOGGER = logging.getLogger(__name__)

s_genre_map = {
    28: MediaGenre.action,
    12: MediaGenre.adventure,
    16: MediaGenre.animation,
    35: MediaGenre.comedy,
    80: MediaGenre.crime,
    18: MediaGenre.drama,
    10751: MediaGenre.family,
    14: MediaGenre.fantasy,
    36: MediaGenre.history,
    27: MediaGenre.horror,
    10402: MediaGenre.music,
    9648: MediaGenre.mystery,
    10749: MediaGenre.romance,
    878: MediaGenre.scifi,
    53: MediaGenre.thriller,
    10752: MediaGenre.war,
    37: MediaGenre.western,
    99: MediaGenre.misc
}

def search_name(name: str, year) -> str:
    """Title as it is searched: without its year, and without the brackets the year was in.
    "The Fifth Element (1997)" must not be searched as "The Fifth Element ()"."""
    if year:
        name = name.replace(str(year), "")
    name = re.sub(r"\(\s*\)|\[\s*\]", " ", name)
    return re.sub(r"\s+", " ", name).strip()


class MetadataTMDb(MetadataBase):
        #thumbnail_size: w92, w154, w185, w342, w500, original
        #backdrop_size: w300, w780, w1280, original
    def __init__(self, api_key, language, thumbnail_size="w500", backdrop_size="w1280"):
        self.tmdb = TMDb()
        self.tmdb.api_key = api_key
        self.tmdb.language = language
        self.thumbnail_size = thumbnail_size
        self.backdrop_size = backdrop_size
        self.tmdb.cache_clear()

    def __genres_from_ids(self, genre_ids):
        genres = []
        for genre_id in genre_ids:
            if genre_id in s_genre_map:
                genres.append(s_genre_map[genre_id])

        return genres

    def parse(self, name, year = None, serie = False):
        if name == "":
            return None

        name = search_name(name, year)

        #Search for movie (Retrieve partiel movie details)
        if (serie is True):
            search = TV().search(name)
        else:
            search = Movie().search(name)
            if len(search) == 0:
                search = TV().search(name)

        if len(search) == 0:
            return None

        tmdb_movie = None

        if year: #If year is specified, try to find the correct movie according to year
            for res in search:
                date = None
                if hasattr(res, "release_date"):
                    date = res.release_date
                elif hasattr(res, "first_air_date"):
                    date = res.first_air_date
                else:
                    continue

                try:
                    if (datetime.datetime.strptime(date, '%Y-%m-%d').year == year): #If more than one movie, try to check for the correct year
                        tmdb_movie = res
                        break
                except Exception:
                    pass #date might not follow format: %Y-%m-%d, - so ignore it

        if tmdb_movie is None:  # If not found, try to find the correct movie by name
            current_score = -99  # Track the highest similarity score

            name_words = set(re.split(r'[:\- ]', name.lower()))  # Split and lower-case the search term once

            for res in search:
                title = getattr(res, "title", getattr(res, "name", None))  # Get title or name, if exists
                if title is None:
                    continue

                title_words = set(re.split(r'[:\- ]', title.lower()))  # Split and lower-case the title once
                common_words = name_words & title_words  # Words in both title and search term
                extra_words = title_words - name_words   # Words in title but not in search term

                score = len(common_words) - len(extra_words)  # Calculate similarity score

                if score > current_score:  # If score is highest, update the match
                    current_score = score
                    tmdb_movie = res

        if tmdb_movie is None:
            return None

        # get cover full url from poster_path
        cover_full_url = None
        if tmdb_movie.poster_path:
            cover_full_url = "https://image.tmdb.org/t/p/" + self.thumbnail_size + tmdb_movie.poster_path

        #get backdrop full url from backdrop_path
        backdrop_full_url = None
        if tmdb_movie.backdrop_path:
            backdrop_full_url = "https://image.tmdb.org/t/p/" + self.backdrop_size + tmdb_movie.backdrop_path

        media_metadata = MediaMetadata()
        media_metadata.set_rate( tmdb_movie.vote_average )
        try:
            if hasattr(tmdb_movie, 'release_date'):
                media_metadata.release_date = datetime.datetime.strptime(tmdb_movie.release_date, '%Y-%m-%d')
        except Exception:
            pass #tmdb_movie.release_date might not follow format: %Y-%m-%d

        if hasattr(tmdb_movie, 'name'):
            media_metadata.set_title( tmdb_movie.name )
        if hasattr(tmdb_movie, 'title'):
            media_metadata.set_title( tmdb_movie.title )

        media_metadata.cover_url = cover_full_url
        media_metadata.backdrop_url = backdrop_full_url
        media_metadata.description = tmdb_movie.overview
        media_metadata.genres = self.__genres_from_ids(tmdb_movie.genre_ids)
        media_metadata.duration_s = self.__duration_s(tmdb_movie)

        return media_metadata

    @staticmethod
    def __duration_s(tmdb_movie) -> int:
        """Duration in seconds, 0 when unknown. The search results do not hold it: one details request, without
        the extra parts the library appends by default (videos, images, ...) so the answer stays small.
        A serie gives the usual duration of its episodes."""
        try:
            if hasattr(tmdb_movie, "title"):
                minutes = Movie().details(tmdb_movie.id, append_to_response="").runtime
            else:
                run_times = TV().details(tmdb_movie.id, append_to_response="").episode_run_time
                minutes = run_times[0] if run_times else 0
            return int(minutes or 0) * 60
        except Exception as e:
            _LOGGER.debug(f"TMDb: no duration for {tmdb_movie.id} ({type(e).__name__})")
            return 0
