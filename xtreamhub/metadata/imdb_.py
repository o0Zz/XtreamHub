import datetime
import re

from ..media import MediaMetadata
from .base import MetadataBase


def runtime_s(runtimes) -> int:
    """First of the runtimes of IMDb (minutes as texts: ["136"], sometimes "USA:136") in seconds, 0 when unknown."""
    for runtime in runtimes or []:
        match = re.search(r"(\d+)\s*$", str(runtime))
        if match:
            return int(match.group(1)) * 60
    return 0


class MetadataImdb(MetadataBase):
    def __init__(self):
        import imdb
        self.imdb = imdb.IMDb()

    def search(self, name, year = None, serie=True):
        if name == "":
            return None

        #Search for movie (Retrieve partiel movie details)
        search = self.imdb.search_movie(name)

        imdb_movie = None
        for i in range(len(search)):
            if 'year' not in search[i].data:
                continue #When year is not avaiable in imdb it means movie is in development

            imdb_movie = search[i]
            if not year or imdb_movie.data['year'] == year: #If more than one movie, try to check for the correct year
                break

        if imdb_movie is not None:
            imdb_movie = self.imdb.get_movie(imdb_movie.movieID) #Retrieve complete movie details
        else:
            imdb_movie = self.imdb.Movie.Movie()

        media_metadata = MediaMetadata()

        if 'rating' in imdb_movie.data:
            media_metadata.set_rate( imdb_movie.data['rating'] )
        if 'year' in imdb_movie.data:
            media_metadata.release_date = datetime.datetime(year=imdb_movie.data['year'], month=1, day=1)
        if 'cover url' in imdb_movie.data:
            media_metadata.cover_url = imdb_movie.data['cover url']
        if 'title' in imdb_movie.data:
            media_metadata.set_title( imdb_movie.data['title'] )
        if 'plot' in imdb_movie.data and len(imdb_movie.data['plot']) > 0:
            media_metadata.description = imdb_movie.data['plot'][0]
        if 'genres' in imdb_movie.data:
            media_metadata.genres = MetadataBase.genres_from_str(imdb_movie.data['genres'])
        if 'cast' in imdb_movie.data:
            actor_list = []
            for actor in imdb_movie.data['cast']:
                actor_list.append(actor.data["name"])
            media_metadata.actors = actor_list
        if 'runtimes' in imdb_movie.data:
            media_metadata.duration_s = runtime_s(imdb_movie.data['runtimes'])
        if 'director' in imdb_movie.data:
            media_metadata.director = imdb_movie.data["director"][0].data["name"]
        return media_metadata
