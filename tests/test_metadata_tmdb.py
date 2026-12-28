import os

import pytest

from xtreamhub.metadata.tmdb import MetadataTMDb
from xtreamhub.utils.httpclient import HTTPClient


# Needs a real TMDb key: TMDB_API_KEY=... pytest -m network
@pytest.mark.network
class TestMetadataTMDB:

    def setup_class(self):
        self.tmdb = MetadataTMDb(HTTPClient(), os.environ["TMDB_API_KEY"], "fr-FR")

    def teardown_class(self):
        pass

    @pytest.mark.parametrize("filename, year, serie, expected_genre, cover_url",  [
        ("Retour Vers Le Futur 1985", 1985, False, "sci-fi", 'https://image.tmdb.org/t/p/w500/y9bs2N5rEM51YBXbU7N5PaXJc6W.jpg'),
        ("Élémentaire 2023", 2023, False, "animation", 'https://image.tmdb.org/t/p/w500/rzY5kUJJ1zGfingV2oHyyxtlGNa.jpg'),
        ("Les Indestructibles", None, False, "animation", 'https://image.tmdb.org/t/p/w500/1xnQ093qUPWOWZHBgw5oEUEcfTe.jpg'),
        ("Les Indestructibles 2", None, False, "animation", 'https://image.tmdb.org/t/p/w500/76esVmxYzzHcfyZFAxiWgskVhZv.jpg'),
        ("Miraculous - Les Aventures de Ladybug et Chat Noir", None, True, "animation", None),
        ("Men In Black 2 (2002)", 2002, False, "sci-fi", "https://image.tmdb.org/t/p/w500/uuCitEX1b1OdWqu8upqoSuIwmoz.jpg"),
        ("Bambi 1948", 1948, False, "animation", None),
        ("Toy Story 1 1996", 1996, False, "animation", None),
        ("Aladdin", 1992, False, "animation", "https://image.tmdb.org/t/p/w500/7Hf6Y7WRRRVDBHn5lJghcXXp4DT.jpg"),
        ("La Flamme 2020", 2020, True, "comedy", None),
        ("Pirata & Capitano", None, False, "animation", None),
        ("Peter Pan", 1953, False, "animation", None),
        ("NEED FOR SPEED", 2014, False, "action", None),
        ("Rio (2011)", 2011, False, "animation", None),
        ("L'Age de glace", None, False, "animation", None),
        ("Vice Versa", 2015, False, "animation", None),
        ("Bambi 2", None, False, "animation", None),
        ("La Petite Sirene 1989", 1989, False, "animation", 'https://image.tmdb.org/t/p/w500/mNUCr8XjBjMqe9N51fp3NtMuuUX.jpg'),
        ("Brave", 2012, False, "animation", 'https://image.tmdb.org/t/p/w500/rFLhPoKAqg4CBQdwTs8sQlbao5M.jpg'),
        ("Beatles 64", 2024, False, "music", 'https://image.tmdb.org/t/p/w500/1vSmZvoEv4VQgw9WkjrbyGnmoKh.jpg'),
        ] )

    def test_metadata_tmdb(self, filename, year, serie, expected_genre, cover_url):
        media_metadata = self.tmdb.search(filename, year, serie)
        assert media_metadata is not None
        assert expected_genre in media_metadata.genres
        assert cover_url is None or cover_url == media_metadata.cover_url
