import copy

import pytest

from xtreamhub import factory
from xtreamhub.config import parse_config
from xtreamhub.metadata.base import MetadataBase

from .test_config import MINIMAL


def config_with_parser(movie_parser):
    data = copy.deepcopy(MINIMAL)
    data["global"]["movie_parser"] = movie_parser
    if movie_parser == "tmdb":
        data["tmdb"] = {"api_key": "key"}
    return parse_config(data)


@pytest.mark.parametrize("movie_parser", ["tmdb", "allocine"])
def test_metadata_sources_can_be_built(movie_parser):
    # Non regression: the allocine source could not be instantiated (abstract helper class)
    assert isinstance(factory.build_metadata_parser(config_with_parser(movie_parser)), MetadataBase)


def test_no_metadata_source():
    assert factory.build_metadata_parser(config_with_parser(None)) is None
