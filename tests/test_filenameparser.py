import pytest

from xtreamhub.utils.filenameparser import FileNameParser


class TestFilenameParser:

    def setup_class(self):
        pass

    def teardown_class(self):
        pass

    @pytest.mark.parametrize("filename, group_name, result",  [
        ("Toy Story 1 1996",                                                                                              "",                                                                               { "title": "Toy Story 1 1996",                         "year": 1996, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("Aladdin 1993",                                                                                                  "",                                                                               { "title": "Aladdin 1993",                             "year": 1993, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("La Flamme (2020) - E01",                                                                                        "La Flamme (2020)",                                                               { "title": "La Flamme (2020)",                         "year": 2020, "serie_season": 1,  "serie_episode": 1,  "serie_episode_title": "Episode 1"}),
        ("A.Very.English.Scandal.2018.Part01.PROPER.MULTi.1080p.WEBRip.x265-NoTag",                                       "A Very English Scandal 2018",                                                    { "title": "A Very English Scandal 2018",              "year": 2018, "serie_season": 1,  "serie_episode": 1,  "serie_episode_title": "Episode 1"}),
        ("House of the Dragon S01 House of the Dragon - S01E04 - Le roi du Détroit",                                      "ⓈⓇ ║  HBO/OCS SERIES",                                                         { "title": "House of the Dragon",                      "year": 0,    "serie_season": 1,  "serie_episode": 4,  "serie_episode_title": "Le roi du Détroit"}),
        ("Le.Flambeau.Les.Aventuriers.de.Chupacabra.S01E01.FRENCH.1080p.WEB.H264-PROPJOE.mkv",                            "Le.Flambeau.Les.Aventuriers.de.Chupacabra.S01E01.FRENCH.1080p.WEB.H264-PROPJOE", { "title": "Le Flambeau Les Aventuriers de Chupacabra","year": 0,    "serie_season": 1,  "serie_episode": 1,  "serie_episode_title": "Episode 1"}),
        ("Avatar The Way of Water 2022 REPACK MULTi VFF 2160p 10bit 4KLight DV HDR10Plus WEBRip DDP 5.1 x265-SAKADOX.mkv","",                                                                               { "title": "Avatar The Way of Water 2022",             "year": 2022, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("La Pat'Patrouille S02 La Pat'Patrouille - S02E14 - Everest, la petite nouvelle",                                "La Pat'Patrouille",                                                              { "title": "La Pat'Patrouille",                        "year": 0,    "serie_season": 2,  "serie_episode": 14, "serie_episode_title": "Everest la petite nouvelle"}),
        ("Grey's Anatomy S16 Grey's Anatomy - S16E07 - La famille",                                                       "Grey's Anatomy",                                                                 { "title": "Grey's Anatomy",                           "year": 0,    "serie_season": 16, "serie_episode": 7,  "serie_episode_title": "La famille"}),
        ("Hawaii 5-0 S05 Hawaii 5-0 - S05E12 - Poina 'ole (Pas oublié)",                                                  "Hawaii 5-0",                                                                     { "title": "Hawaii 5 0",                               "year": 0,    "serie_season": 5,  "serie_episode": 12, "serie_episode_title": "Poina 'ole (Pas oublié)"}),
        ("|FR|VO| Alice au pays des merveilles",                                                                          "",                                                                               { "title": "Alice au pays des merveilles",             "year": 0,    "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("Brutus.Vs.César.2020.FRENCH.1080p.WEB - DL.mp4",                                                                "",                                                                               { "title": "Brutus Vs César 2020",                     "year": 2020, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("Colombiana.2011.DVDRip.{x264 + HE - AAC}{Fr - Eng - Com}.mkv",                                                  "",                                                                               { "title": "Colombiana 2011",                          "year": 2011, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("The.Croods.2013.FRENCH.BDRip.XviD - RELiC.avi",                                                                 "",                                                                               { "title": "The Croods 2013",                          "year": 2013, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("Moi, moche et méchant 2.mp4",                                                                                   "",                                                                               { "title": "Moi moche et méchant 2",                   "year": 0,    "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("Miraculous - 2x00 - Pire Noël - HDTV 1080P AAC.mp4",                                                            "Miraculous",                                                                     { "title": "Miraculous",                               "year": 0,    "serie_season": 2,  "serie_episode": 0,  "serie_episode_title": "Pire Noël"}),
        ("L'Age De Glace 1.HDLight.1080p.Multi.x264-KBNawak.mkv",                                                         "Miraculous",                                                                     { "title": "L'Age De Glace 1",                         "year": 0,    "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("L'Age De Glace 2.HDLight.1080p.Multi.x264-KBNawak.mkv",                                                         "",                                                                               { "title": "L'Age De Glace 2",                         "year": 0,    "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("L'Age De Glace 3.HDLight.1080p.Multi.x264-KBNawak.mkv",                                                         "",                                                                               { "title": "L'Age De Glace 3",                         "year": 0,    "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("[10+] Harry.Potter.A.L.Ecole.Des.Sorciers.2001.MULTI.1080p.BluRay.HDLight.AC3.x264-gismo65.mkv",                "",                                                                               { "title": "Harry Potter A L Ecole Des Sorciers 2001", "year": 2001, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("Les Tuche 2 (2016) French AC3 BluRay 1080p x264.GHT.mkv",                                                       "",                                                                               { "title": "Les Tuche 2 (2016)",                       "year": 2016, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("Beatles 64.2024.VOSTFR.DOC.720p.DSNP.WEB.DDP5.1.H264-TyHD.mkv",                                                 "",                                                                               { "title": "Beatles 64 2024",                          "year": 2024, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("Money.Electric.The.Bitcoin.Mystery.2024.DOC.VOSTFR.720p.WEB.H264-PiCKLES.mkv",                                  "",                                                                               { "title": "Money Electric The Bitcoin Mystery 2024",  "year": 2024, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("Le monde selon Elon Musk (2023) DOC ARTE - WebDL French 1080p x264 (Elon Musk’s Twitter Takeover).mkv",         "",                                                                               { "title": "Le monde selon Elon Musk (2023)",          "year": 2023, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("[12] The Fifth Element (1997) Remastered MULTi [1080p] BluRay x264-PopHD.mkv", "Films enfants", { "title": "The Fifth Element (1997)", "year": 1997, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("Les.12.Travaux.D'Astérix.1976.RESTAUREE.1080p.BluRay.HEVC.DTS.mkv", "", { "title": "Les 12 Travaux D'Astérix 1976", "year": 1976, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("[7] Beethoven.1992.VFi.1080p.BluRay.mHD.x264.AC3-ROMKENT.mkv", "", { "title": "Beethoven 1992", "year": 1992, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
        ("Gabbys Dollhouse 2025 VFQ.mkv", "", { "title": "Gabbys Dollhouse 2025", "year": 2025, "serie_season": 0,  "serie_episode": 0,  "serie_episode_title": ""}),
    ] )

    def test_filename_parse(self, filename, group_name, result):
        ret = FileNameParser(filename, group_name)

        assert ret.title ==               result["title"],                f"Incorrect title for {result['filename']} (Expected: '{result['title']}' - Got: '{ret.title}')"
        assert ret.year ==                result["year"],                 f"Incorrect year for {result['filename']}"
        assert ret.season ==        result["serie_season"],         f"Incorrect serie_season for {result['filename']}"
        assert ret.episode ==       result["serie_episode"],        f"Incorrect serie_episode for {result['filename']}"
        assert ret.episode_title == result["serie_episode_title"],  f"Incorrect serie_episode_title for {result['filename']}"


@pytest.mark.parametrize("filename, year", [
    ("1917 (2019).mkv", 2019),
    ("2001 A Space Odyssey (1968).mkv", 1968),
    ("2001.A.Space.Odyssey.1968.1080p.mkv", 1968),
    ("1917.mkv", 0),
    ("Movie 2019 1920x1080.mkv", 2019),
    ("Fargo (2014) - S02E01 - Waiting for 1979.mkv", 2014),
])
def test_year(filename, year):
    assert FileNameParser(filename).year == year


@pytest.mark.parametrize("filename, is_serie", [
    ("Dune Part 2 (2024).mkv", False),
    ("Dune.Part.2.2024.mkv", False),
    ("Some.Serie.Part02.mkv", True),
    ("Some Serie Part 02.mkv", True),
])
def test_a_part_is_an_episode_only_with_two_digits(filename, is_serie):
    assert FileNameParser(filename).is_serie() is is_serie


@pytest.mark.parametrize("filename, expected", [
    ("a.mkv", ("a", ".mkv")), ("a.webm", ("a", ".webm")), ("a.m3u8", ("a", ".m3u8")), ("a.x264-Team", ("a.x264-Team", "")), ("a", ("a", "")),
])
def test_splitext(filename, expected):
    assert FileNameParser.splitext(filename) == expected
