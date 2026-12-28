import pytest

from xtreamhub.metadata.tmdb import search_name


@pytest.mark.parametrize("name, year, expected", [
    ("The Fifth Element (1997)", 1997, "The Fifth Element"),      # Non regression: "The Fifth Element ()" found nothing
    ("The Fifth Element [1997]", 1997, "The Fifth Element"),
    ("Tout Simplement Noir 2020", 2020, "Tout Simplement Noir"),
    ("Les Tuche 2 (2016)", 2016, "Les Tuche 2"),
    ("1917 (2019)", 2019, "1917"),
    ("2012 (2012)", 2012, "2012 (2012)"),                         # The title is the year
    ("Aladdin", 0, "Aladdin"),
    ("Aladdin", None, "Aladdin"),
    ("Blade Runner 2049 (2017)", 2017, "Blade Runner 2049"),
])
def test_search_name(name, year, expected):
    assert search_name(name, year) == expected
