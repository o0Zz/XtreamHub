import pytest

from xtreamhub.metadata.allocine import MetadataAllocine


@pytest.mark.network
class TestMetadataAllocine:

    def setup_class(self):
        self.allocine = MetadataAllocine()

    def teardown_class(self):
        pass

    @pytest.mark.parametrize("filename, year, serie, expected_genre",  [
        #("La Flamme 2020", 2020, True, "animation"),
        ("Miraculous", None, True, "animation"),
        ("Pirata & Capitano", None, False, "animation"),
        ("Peter Pan", 1953, False, "animation"),
        #("NEED FOR SPEED", 2014, False, "action"),
        ("Rio", None, False, "animation"),
        ("L'Age de glace", None, False, "animation"),
        ("Vice Versa", 2015, False, "animation"),
        #("Bambi 2", None, False, "animation")
        ] )

    def test_metadata_allocine(self, filename, year, serie, expected_genre):
        media_metadata = self.allocine.parse(filename, year, serie)
        assert media_metadata is not None
        assert expected_genre in media_metadata.genres
