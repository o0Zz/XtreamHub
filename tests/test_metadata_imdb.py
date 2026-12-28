import pytest

from xtreamhub.metadata.imdb_ import MetadataImdb


@pytest.mark.network
class TestMetadataIMDB:

    def setup_class(self):
        self.imdb = MetadataImdb()

    def teardown_class(self):
        pass

    @pytest.mark.skip(reason="Not supported anymore")
    @pytest.mark.parametrize("filename, year, serie, expected_genre",  [
        ("NEED FOR SPEED", 2014, False, "action"),
        ("Rio", None, False, "animation"),
        ("L'Age de glace", None, False, "animation"),
        ] )

    def test_filename_parse(self, filename, year, serie, expected_genre):
        media_metadata = self.imdb.search(filename, year, serie)
        assert media_metadata is not None
        assert expected_genre in media_metadata.genres
