import copy


from xtreamhub import factory
from xtreamhub.config import parse_config
from xtreamhub.metadata.base import MetadataBase

from .test_config import MINIMAL


def config_with_source(metadata_source):
    data = copy.deepcopy(MINIMAL)
    data["global"]["metadata_source"] = metadata_source
    if metadata_source == "tmdb":
        data["tmdb"] = {"api_key": "key"}
    return parse_config(data)


def test_metadata_source_can_be_built():
    assert isinstance(factory.build_metadata_source(config_with_source("tmdb"), None), MetadataBase)


def test_no_metadata_source():
    assert factory.build_metadata_source(config_with_source(None), None) is None
