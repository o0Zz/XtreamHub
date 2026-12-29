import re
from abc import ABC, abstractmethod

from ..media import MediaGenre

GENRES = {
    "action": MediaGenre.action,
    "aventure": MediaGenre.adventure,
    "adventure": MediaGenre.adventure,
    "animation": MediaGenre.animation,
    "dessin animé": MediaGenre.animation,
    "biopic": MediaGenre.biography,
    "biography": MediaGenre.biography,
    "biographie" : MediaGenre.biography,
    "comédie": MediaGenre.comedy,
    "comédie dramatique": MediaGenre.comedy,
    "comédie musicale": MediaGenre.comedy,
    "comedy": MediaGenre.comedy,
    "policier": MediaGenre.crime,
    "crime": MediaGenre.crime,
    "divers": MediaGenre.misc,
    "drama": MediaGenre.drama,
    "drame": MediaGenre.drama,
    "famille": MediaGenre.family,
    "family": MediaGenre.family,
    "familial": MediaGenre.family,
    "fantastique": MediaGenre.fantasy,
    "fantasy": MediaGenre.fantasy,
    "historique": MediaGenre.history,
    "history": MediaGenre.history,
    "histoire": MediaGenre.history,
    "epouvante-horreur": MediaGenre.horror,
    "horror": MediaGenre.horror,
    "horreur": MediaGenre.horror,
    "musical": MediaGenre.music,
    "music": MediaGenre.music,
    "musique": MediaGenre.music,
    "espionnage": MediaGenre.mystery,
    "mystery": MediaGenre.mystery,
    "mystère": MediaGenre.mystery,
    "romance": MediaGenre.romance,
    "science fiction": MediaGenre.scifi,
    "science-fiction": MediaGenre.scifi,
    "sci-fi": MediaGenre.scifi,
    "evenement sportif": MediaGenre.sport,
    "sport": MediaGenre.sport,
    "thriller": MediaGenre.thriller,
    "guerre": MediaGenre.war,
    "war": MediaGenre.war,
    "western": MediaGenre.western,
    "documentary": MediaGenre.documentary,
    "documentaire": MediaGenre.documentary,
    "téléfilm": MediaGenre.telefilm,
}

# Age ratings that hold no number. PG has no age of its own: 8 is what the BBFC advises
_AGES = {"U": "0", "UC": "0", "TP": "0", "G": "0", "TV-Y": "0", "TV-G": "0", "PG": "8", "TV-PG": "8", "R": "17", "TV-MA": "17"}


class MetadataBase(ABC):
    """An online source of metadata (TMDb, IMDb)."""

    @abstractmethod
    def search(self, name, year=None, serie=False):
        """Search a movie or a serie by title. Returns a MediaMetadata, or None when nothing was found.
        year: 0 or None when unknown. May raise on a network error."""
        raise NotImplementedError("Must be implemented by Subclasses !")

    @staticmethod
    def age_from_rating(rating) -> str:
        """"12A" -> "12", "TP" -> "0", "PG-13" -> "13". Empty when it tells no age."""
        rating = str(rating or "").strip().upper()
        digits = re.search(r"\d+", rating)
        return _AGES.get(rating) or (digits.group() if digits else "")

    @staticmethod
    def genres_from_str(genre_list) -> list:
        """Translate the genre names of a source (french or english) into MediaGenre. Unknown names are dropped."""
        genres = []
        for genre in genre_list:
            genre = GENRES.get(genre.strip().lower())
            if genre is not None and genre not in genres:
                genres.append(genre)
        return genres
