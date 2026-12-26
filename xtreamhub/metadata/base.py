from abc import ABC, abstractmethod

from ..media import MediaGenre

s_genre_map = {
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

class MetadataBase(ABC):
    """An online source of metadata (TMDb, Allocine, IMDb)."""

    @abstractmethod
    def parse(self, name, year=None, serie=False):
        """Search a movie or a serie by title. Returns a MediaMetadata, or None when nothing was found.
        year: 0 or None when unknown. May raise on a network error."""
        raise NotImplementedError("Must be implemented by Subclasses !")

    @staticmethod
    def genres_from_str(genre_list) -> list:
        """Translate the genre names of a source (french or english) into MediaGenre. Unknown names are dropped."""
        genres = []
        for genre in genre_list:
            genre = s_genre_map.get(genre.strip().lower())
            if genre is not None and genre not in genres:
                genres.append(genre)
        return genres
