import os
import time

from xtreamhub.utils.m3u import M3u

PLAYLIST = os.path.join(os.path.dirname(os.path.realpath(__file__)), "playlist.m3u")


class TestM3U:

    def setup_class(self):
        pass

    def teardown_class(self):
        pass

    def test_load_m3u(self):
        m3u = M3u()

        assert m3u.load(PLAYLIST)
        entries = m3u.get_entries()
        assert len(entries) == 12

        tf1 = entries[0]
        assert tf1.get_name() == "FR | TF1 HD"
        assert tf1.get_tvg_id() == "tf1.fr"
        assert tf1.get_logo() == "https://logo.example.org/tf1.png"
        assert tf1.get_group_title() == "FR | TNT"
        assert tf1.get_url() == "http://provider.example.org:8080/live/user/pass/1001.ts"
        assert entries[7].get_name() == "Le Fabuleux Destin d'Amélie Poulain"

    def test_quote_in_name(self):
        nonregression_extinf = """#EXTM3U
#EXTINF:-1 tvg-ID="" tvg-name=""Cours ma jolie cours." - 2022" tvg-logo="https://image.tmdb.org/t/p/w600_and_h900_bestv2/9xf3aiAxjx2H34EwwVFFlOrr0nt.jpg" group-title="ⓋⒹ || RÉCEMMENT AJOUTÉE","Cours ma jolie, cours." - 2022
http://provider.example.org:8080/movie/xxxxx/204553.mkv
"""
        m3u = M3u()
        assert m3u.load_from_buffer(nonregression_extinf)
        assert len(m3u.get_entries()) == 1

    def test_comma_in_id_name(self):
        complex_extinf = """#EXTM3U
#EXTINF:-1 tvg-ID = "id,"   tvg-name = "name," tvg-logo="https://logo" group-title="title", "the title with , = this
http://link
"""
        m3u = M3u()
        assert m3u.load_from_buffer(complex_extinf)
        assert len(m3u.get_entries()) == 1

    def test_performances(self, tmp_path):
        # A playlist of the size a provider sends (13 000 entries), generated: no real playlist in the repository
        lines = ["#EXTM3U"]
        for i in range(13000):
            lines.append(f'#EXTINF:-1 tvg-ID="ch{i}.fr" tvg-name="Channel {i}" tvg-logo="https://logo.example.org/{i}.png" group-title="Group {i % 50}",Channel {i}')
            lines.append(f"http://provider.example.org:8080/live/user/pass/{i}.ts")
        playlist = tmp_path / "big.m3u"
        playlist.write_text("\n".join(lines) + "\n", encoding="utf-8")
        m3u = M3u()

        time_startload = time.monotonic()
        assert m3u.load(str(playlist))
        time_endload = time.monotonic()
        assert len(m3u.get_entries()) == 13000
        assert time_endload - time_startload < 2.0  # Generous: only catches a pathological regression, not a busy machine

        time_startget = time.monotonic()
        for m3u_entry in m3u.get_entries():
            full_url = m3u_entry.get_url()
            name = m3u_entry.get_name()
            groupe_title = m3u_entry.get_group_title()
            logo = m3u_entry.get_logo()
            tvg_id = m3u_entry.get_tvg_id()
        time_endget = time.monotonic()
        assert time_endget - time_startget < 1.0


def load(text):
    m3u = M3u()
    return m3u.load_from_buffer(text), m3u.get_entries()


def test_options_of_other_players_are_not_urls():
    loaded, [entry] = load("#EXTM3U\n#EXTINF:-1 tvg-id=\"a\",A\n#EXTGRP:News\n#EXTVLCOPT:http-user-agent=x\n#KODIPROP:a=b\n\nhttp://a\n")
    assert loaded
    assert (entry.get_url(), entry.get_group_title(), entry.get_name()) == ("http://a", "News", "A")


def test_a_line_that_cannot_be_read_only_loses_its_entry(caplog):
    loaded, entries = load('#EXTM3U\n#EXTINF:-1 no name\nhttp://bad\nhttp://alone\n#EXTINF:-1 a="never closed,B\nhttp://b\n#EXTINF:-1,C\nhttp://c\n')
    assert loaded
    assert [entry.get_url() for entry in entries] == ["http://c"]
    assert "http://" not in caplog.text


def test_a_playlist_without_any_valid_entry_is_refused():
    assert not load("#EXTM3U\nhttp://a\nhttp://b\n")[0]
    assert load("#EXTM3U\n")[0]


def test_attributes_without_quotes():
    _loaded, [entry, other] = load('#EXTM3U\n#EXTINF:120.5 tvg-id=a.fr group-title="My News" tvg-logo=http://l/a.png,A, the = channel\nhttp://a\n#EXTINF:-1 tvg-id=,B\nhttp://b\n')
    assert (entry.get_tvg_id(), entry.get_group_title(), entry.get_logo(), entry.get_name(), entry.get_duration()) == ("a.fr", "My News", "http://l/a.png", "A, the = channel", 120.5)
    assert (other.get_tvg_id(), other.get_name()) == ("", "B")
