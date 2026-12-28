import pytest

from xtreamhub.media import MediaType
from xtreamhub.providers.m3u import ProviderM3u

HOST = "http://provider.example.org"


@pytest.mark.parametrize("extinf, url, expected", [
    ('-1 tvg-id="tf1.fr",TF1', f"{HOST}/1.ts", MediaType.Live),
    ('-1 tvg-id="",TF1', f"{HOST}/1.ts", MediaType.Live),
    ("-1,TF1", f"{HOST}/tf1/index.m3u8?token=a", MediaType.Live),       # Non regression: was a movie
    ("-1,Channel S01E02", f"{HOST}/live/user/pass/1.ts", MediaType.Live),
    ("-1,Radio", "rtsp://provider.example.org/radio", MediaType.Live),
    ('-1 tvg-id="",Dune (2021)', f"{HOST}/dune.mkv", MediaType.Movie),  # Non regression: was a channel
    ('-1 tvg-id="",Dune (2021)', f"{HOST}/movie/user/pass/2.ts", MediaType.Movie),
    ("5400,Dune (2021)", f"{HOST}/dune", MediaType.Movie),
    ('-1 tvg-id="",Fargo S01E02', f"{HOST}/series/user/pass/3.mkv", MediaType.Serie),
])
def test_type_of_an_entry(tmp_path, extinf, url, expected):
    playlist = tmp_path / "playlist.m3u"
    playlist.write_text(f"#EXTM3U\n#EXTINF:{extinf}\n{url}\n", encoding="utf-8")
    provider = ProviderM3u("m3u", str(playlist), [], None, None, None)

    provider.refresh()

    [media] = provider.get_media_list()
    assert media.get_type() == expected


def test_a_movie_keeps_the_extension_of_its_address(tmp_path):
    playlist = tmp_path / "playlist.m3u"
    playlist.write_text(f"#EXTM3U\n#EXTINF:-1,Dune\n{HOST}/dune.mp4?token=a.b\n", encoding="utf-8")
    provider = ProviderM3u("m3u", str(playlist), [], None, None, None)
    provider.refresh()
    assert provider.get_media_list()[0].get_metadata().extension == ".mp4"
