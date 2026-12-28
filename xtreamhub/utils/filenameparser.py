import datetime
import logging
import os
import re

_LOGGER = logging.getLogger(__name__)

# What a player can play. A folder also holds subtitles, posters, unfinished downloads...
VIDEO_EXTENSIONS = frozenset([".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".mpg", ".mpeg", ".ts", ".m2ts", ".mts", ".webm", ".flv", ".vob",
                              ".divx", ".ogv", ".3gp"])

# Longer than the 3 characters an extension usually has
_LONG_EXTENSIONS = frozenset([".webm", ".mpeg", ".m2ts", ".divx", ".m3u8"])

# A release name holds its title first: it ends at the first of these words
EXCLUDED_WORDS = frozenset([
    "multi",
    "bluray",
    "x264",
    "h264",
    "x265",
    "h265",
    "bdrip",
    "xvid",
    "web",
    "webrip",
    "dvdrip",
    "hdrip",
    "dvd",
    "hdtv",
    "hevc",
    "2160p",
    "1080p",
    "720p",
    "4k",
    "ac3",
    "aac",
    "hdlight",
    "vff",
    "vfi",
    "vfq",
    "fr",
    "vo",
    "vof",
    "vostfr",
    "french",
    "fench",
    "truefrench",
    "truefench",
    "custom",
    "repack",
    "proper",
    "remastered",
    "restauree",
    "restaurée",
    "remaster",
    "unrated",
    "uncut",
    "doc",
])

class FileNameParser:
    def __init__(self, filename, group_name=""):
        self.type = ""
        self.title = ""
        self.year = 0
        self.season = 0
        self.episode = 0
        self.episode_title = ""
        self.group_name = group_name
        self.filename = filename

        name_wo_ext = FileNameParser.splitext(filename)[0]
        if not self._parse_serie(name_wo_ext):
            self._parse_movie(name_wo_ext)

    @staticmethod
    def splitext(filename):
        name_wo_ext, ext = os.path.splitext(filename)
        if len(ext) > 4 and ext.lower() not in _LONG_EXTENSIONS:
            return filename, ""
        return name_wo_ext, ext

    def __repr__(self):
        return '{"filename": "%s", "title": "%s", "year": %d, "season": %d, "episode": %d, "episode_title": "%s"},\n' % (self.filename, self.title, self.year, self.season, self.episode, self.episode_title)

    @staticmethod
    def __parse_year(text):
        """The year between brackets, else the last one: "1917 (2019)", "2001 A Space Odyssey 1968". 0 when there is none."""
        for pattern in (r"[(\[]\s*([12]\d{3})\s*[)\]]", r"(?<!\d)([12]\d{3})(?!\d|x\d)"):  # Not the 1920 of 1920x1080
            years = [int(year) for year in re.findall(pattern, text, re.I) if 1900 <= int(year) <= datetime.datetime.now().year]
            if years:
                return years[-1]
        return 0

    def __parse_title_name(self, title, allow_empty_title=False):
        filtered_title = ""

        # Remove only content between matching pairs of [], {}, or <>
        title = re.sub(r'\[(.*?)\]', '', title)
        title = re.sub(r'\{(.*?)\}', '', title)
        # () is kept: it can hold the season / episode
        title = re.sub(r'<(.*?)>', '', title)

        words = re.split(r'[;,*\-\|.\s]+', title)  # Split name by: ";,*-|. "
        for word in words:
            word = word.strip()
            word_lower = word.lower()

            if len(word_lower) == 0:
                continue

            if word_lower in EXCLUDED_WORDS:
                if len(filtered_title) > 0 or allow_empty_title: #Don't exit now, we didn't determine any title yet
                    break
                else:
                    continue

            filtered_title = filtered_title + word + " "

        return filtered_title.strip()

    def _parse_serie(self, filename):

        #Explanation, regex look for:
        #S01E01 | S1E01 | 1x1 | Season1ep2 | Season 1 episode 2 | 1 x 2 | 1 e3
        #But do not match episode number bigger than 2 digit (Do not match: 1x123, 1x1234, ...) - Done with "(?!\d)"
        episode_only=False
        season_regexp = r"(?:s|saison|season)?\s?(\d{1,2})\s?(?:e|x|episode|épisode|ep)\s?(\d{1,2})(?!\d)"
        season_episode = re.findall(season_regexp, filename, re.I)
        if not season_episode:
            episode_only=True
            season_regexp = r"[\.|\s](e|episode|épisode|ep|part(?=\s?\d\d))\s?(\d{1,2})(?!\d)"  # "Part01" is an episode, "Dune Part 2" a movie
            season_episode = re.findall(season_regexp, filename, re.I)

        if season_episode:
            self.type = "serie"

            if episode_only:
                self.season = 1
                self.episode = int(season_episode[0][1])
            else:
                self.season = int(season_episode[0][0])
                self.episode = int(season_episode[0][1])

            match = re.search(season_regexp, filename, re.I)
            begin_episode = match.regs[0][0]
            end_episode = match.regs[-1][1]
            self.title = self.__parse_title_name( filename[:begin_episode] )
            self.episode_title = self.__parse_title_name( filename[end_episode:], True )

                #Remove season (S 01, ...) from title
            season_in_title = re.search(r"(?:s|saison|season)\s?(\d{1,2})", self.title, re.I)
            if season_in_title:
                begin_season = season_in_title.regs[0][0]
                self.title = self.__parse_title_name(self.title[:begin_season])

            if self.episode_title == "":
                self.episode_title = "Episode %d" % self.episode

            if self.title == "":
                self.title = self.__parse_title_name(self.group_name)

            self.group_name = self.title
            # The title of an episode can hold a year too
            self.year = self.__parse_year(filename[:begin_episode]) or self.__parse_year(filename)

            _LOGGER.debug("%s => [Serie] Title: %s / %dx%d / %s" % (filename, self.title, self.season, self.episode, self.episode_title))
            return True

        return False

    def _parse_movie(self, filename):
        # Todo remove [Torrent9] my movie...

        self.type = "movie"
        self.title = self.__parse_title_name(filename)
        self.year = self.__parse_year(filename)
        if self.title == str(self.year):
            self.year = 0  # "1917.mkv": the title, not the year

        _LOGGER.debug("%s =>[Movie] Name: %s / Year: %d" % (filename, self.title, self.year))
        return True


    def is_serie(self):
        return self.type == "serie"
