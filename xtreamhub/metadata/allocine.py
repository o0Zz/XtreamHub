import base64
import datetime
import json
import logging
import re
import urllib

import requests

from ..media import MediaMetadata
from .base import MetadataBase

_LOGGER = logging.getLogger(__name__)

_ISO_DURATION = re.compile(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$")


def iso_duration_s(text) -> int:
    """ISO 8601 duration of the page ("PT1H56M", "PT2H00M00S") in seconds, 0 when it is not one."""
    match = _ISO_DURATION.match(text) if isinstance(text, str) else None
    if match is None:
        return 0
    hours, minutes, seconds = (int(group or 0) for group in match.groups())
    return hours * 3600 + minutes * 60 + seconds


class Allocine:
    """Reads the pages of allocine.fr (no public API)."""

    def _get_movie_details(self, movie_id):
        MOVIE_DETAIL_URL = "https://www.allocine.fr/film/fichefilm_gen_cfilm=%d.html"
        EXTRACT_MOVIE_JSON_INFOS = r'<script type="application/ld\+json">(.*?)</script>'

        _LOGGER.debug("Retrieving movie metadata: %d" % (movie_id))
        page_html = self.__download_page_url(MOVIE_DETAIL_URL % movie_id)

        info_dict = None
        try:
            info_json = re.search(EXTRACT_MOVIE_JSON_INFOS, page_html, re.DOTALL | re.MULTILINE).group(1)
            info_dict = json.loads(info_json)
        except Exception:
            _LOGGER.error("Unable to get movie metadata for id: %d !" % (movie_id))
            return None

        return info_dict

    def _get_serie_details(self, serie_id):
        MOVIE_DETAIL_URL = "https://www.allocine.fr/series/ficheserie_gen_cserie=%d.html"
        EXTRACT_SERIES_JSON_INFOS = r'<script type="application/ld\+json">(.*?)</script>'

        _LOGGER.debug("Retrieving serie metadata: %d" % (serie_id))
        page_html = self.__download_page_url(MOVIE_DETAIL_URL % serie_id)

        info_dict = None
        try:
            info_json = re.search(EXTRACT_SERIES_JSON_INFOS, page_html, re.DOTALL | re.MULTILINE).group(1)
            info_dict = json.loads(info_json)
        except Exception:
            _LOGGER.error("Unable to get serie metadata for id: %d !" % (serie_id))
            return None

        return info_dict

    def get_details(self, movie_serie_info):
        if movie_serie_info["type"] == "serie":
            return self._get_serie_details(movie_serie_info["id"])

        return self._get_movie_details(movie_serie_info["id"])

    def _extract_info_from_html(self, movie_serie_name, page_html):
        FIND_ENTRY_REGEXP = r'<li class="mdl">(.*?)</li>'
        EXTRACT_ENTRY_INFO = r'data-src="(.*?)".*?<span class="([\w=]+) meta-title-link">(.*?)</span>'
        EXTRACT_ENTRY_YEAR = r'<span class="date">.*?(\d{4})</span>'
        URL_MOVIE_REGEXP = r'cfilm=(.*?)\.html'
        URL_SERIE_REGEXP = r'cserie=(.*?)\.html'

        ret_list = []
        movie_html_list = re.findall(FIND_ENTRY_REGEXP, page_html, re.DOTALL | re.MULTILINE)

        for (movie_html) in movie_html_list:
            try:
                img, link_b64, title = re.search(EXTRACT_ENTRY_INFO, movie_html, re.DOTALL | re.MULTILINE).groups()
            except Exception:
                _LOGGER.warning(f"Unable to determine basic movie metadata for '{movie_html}'")
                continue

            year = None
            try:
                year = re.search(EXTRACT_ENTRY_YEAR, movie_html, re.DOTALL | re.MULTILINE).group(1)
            except Exception:
                _LOGGER.debug(f"Date not available for '{title}'")

            movie_id = None
            serie_id = None
            try:
                decoded_url = base64.b64decode("".join(link_b64.split("ACr"))).decode(
                    "utf-8")  # WTF: reverse engineered from allocine javascript

                re_url_match = re.search(URL_MOVIE_REGEXP, decoded_url, re.DOTALL | re.MULTILINE)
                if re_url_match:
                    movie_id = re_url_match.group(1)

                re_url_match = re.search(URL_SERIE_REGEXP, decoded_url, re.DOTALL | re.MULTILINE)
                if re_url_match:
                    serie_id = re_url_match.group(1)

            except Exception:
                _LOGGER.warning(
                    f"Unable to determine movie or serie ID for '{movie_serie_name}' (Base64: {link_b64})")
                continue

            if movie_id is None and serie_id is None:
                continue

            movie_serie = {}
            movie_serie["title"] = title
            movie_serie["cover_url"] = img
            if year is not None:
                movie_serie["year"] = int(year)

            if movie_id is not None:
                movie_serie["type"] = "movie"
                movie_serie["id"] = int(movie_id)

            if serie_id is not None:
                movie_serie["type"] = "serie"
                movie_serie["id"] = int(serie_id)

            ret_list.append(movie_serie)

        return ret_list

    def search_for_movie(self, movie_name):
        url = f"https://www.allocine.fr/rechercher/movie/?q={urllib.parse.quote(movie_name)}"  # .decode('utf-8').encode('iso-8859-1')
        _LOGGER.info(f"Searching for Allocine movie: {url}")
        page_html = self.__download_page_url(url)
        return self._extract_info_from_html(movie_name, page_html)

    def search_for_series(self, movie_name):
        url = f"https://www.allocine.fr/rechercher/series/?q={urllib.parse.quote(movie_name)}"  # .decode('utf-8').encode('iso-8859-1')
        _LOGGER.info(f"Searching for Allocine serie: {url}")
        page_html = self.__download_page_url(url)
        return self._extract_info_from_html(movie_name, page_html)

    def __download_page_url(self, url):

        status_code = 0
        try:
            resp = requests.request("GET", url)
            status_code = resp.status_code
            if (resp.status_code/100) == 2:
                resp.encoding = "utf-8"
                return resp.text
        except Exception:
            pass

        _LOGGER.error("Error while downloading URL: %s (Status code: %d)" % (url, status_code))
        return ""

class MetadataAllocine(MetadataBase):
    def __init__(self):
        self.allocine = Allocine()

    def parse(self, name, year=None, serie=True):
        if name == "":
            return None

        movie_list = self.allocine.search_for_movie(name)

        allocine_movie = None
        found = False

        for i in range(len(movie_list)):
            allocine_movie = movie_list[i]

            # If year is not provided (take the first movie),
            # If year is provided, try to match it
            if not year or ('year' in allocine_movie and allocine_movie['year'] == year):
                found = True
                break

        if not found or (serie is True):
            serie_list = self.allocine.search_for_series(name)
            for i in range(len(serie_list)):
                allocine_movie = serie_list[i]

                # If year is not provided (take the first movie),
                # If year is provided, try to match it
                if not year or ('year' in allocine_movie and allocine_movie['year'] == year):
                    found = True
                    break

        if not found:
            if len(movie_list) > 0:
                allocine_movie = movie_list[0]
            if len(serie_list) > 0:
                allocine_movie = serie_list[0]

        if allocine_movie is not None:
            movie_info = self.allocine.get_details(allocine_movie)
            if movie_info is not None:
                allocine_movie.update(movie_info)  # Retrieve complete movie details

        if allocine_movie is None:
            return None

        media_metadata = MediaMetadata()

        if 'aggregateRating' in allocine_movie and 'ratingValue' in allocine_movie['aggregateRating']:
            media_metadata.set_rate(allocine_movie['aggregateRating']['ratingValue'])
        if 'year' in allocine_movie:
            media_metadata.release_date = datetime.datetime(year=allocine_movie['year'], month=1, day=1)
        if 'cover_url' in allocine_movie:
            media_metadata.cover_url = allocine_movie['cover_url']
        if 'name' in allocine_movie:
            media_metadata.set_title(allocine_movie['name'])
        if 'description' in allocine_movie:
            media_metadata.description = allocine_movie['description']
        if 'genre' in allocine_movie:
            media_metadata.genres = MetadataBase.genres_from_str(allocine_movie['genre'])
        if 'actor' in allocine_movie:
            actor_list = []
            if isinstance(allocine_movie["actor"], list):
                for actor in allocine_movie['actor']:
                    actor_list.append(actor["name"])
            elif isinstance(allocine_movie["actor"], dict):
                actor_list.append(allocine_movie["actor"]["name"])
            media_metadata.actors = actor_list
        if 'director' in allocine_movie:
            if isinstance(allocine_movie["director"], dict):
                media_metadata.director = allocine_movie["director"]["name"]
            elif isinstance(allocine_movie["director"], list):
                media_metadata.director = allocine_movie["director"][0]["name"]
        if 'duration' in allocine_movie:
            media_metadata.duration_s = iso_duration_s(allocine_movie["duration"])

        return media_metadata
