"""Duration of a movie of a movie, without network."""
import pytest

from xtreamhub.media import MediaBase, MediaMetadata, MediaType
from xtreamhub.metadata.imdb_ import runtime_s
from xtreamhub.metadata.resolver import MetadataResolver


@pytest.mark.parametrize("runtimes, expected", [
    (["136"], 136 * 60),
    (["USA:142", "120"], 142 * 60),
    ([], 0),
    (None, 0),
    (["unknown"], 0),
])
def test_imdb_duration(runtimes, expected):
    assert runtime_s(runtimes) == expected


def test_duration_is_kept_in_the_cache():
    class Source:
        calls = 0

        def search(self, name, year=None, serie=False):
            Source.calls += 1
            return MediaMetadata(title=name, cover_url="http://cover", duration_s=5400)

    cache = {}
    resolver = MetadataResolver(cache, Source())
    media = MediaBase(None, MediaType.Movie, MediaMetadata(title="Dune"))

    assert resolver.resolve(media).duration_s == 5400
    assert MetadataResolver(cache, Source()).resolve(media).duration_s == 5400
    assert Source.calls == 1  # The second answer came from the cache
