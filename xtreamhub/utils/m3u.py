import logging
import re

from .httpclient import HTTPError
from .stopwatch import Stopwatch

_LOGGER = logging.getLogger(__name__)

_DURATION = re.compile(r"#EXTINF:\s*(-?\d+(?:\.\d+)?)")


class M3uEntry:

    def __init__(self):
        self.url = None
        self.duration = -1.0
        self.properties = {}

    def parse_extinfo(self, m3u_extinfo) -> bool:
        """#EXTINF:-1 key1="value1" key2=value2, name

        False when the line cannot be understood."""
        self.properties = {}
        duration = _DURATION.match(m3u_extinfo)
        if duration:
            self.duration = float(duration.group(1))

        current_pos = 0
        try:
            while True:
                comma_pos = m3u_extinfo.index(',', current_pos) + 1
                key_pos = m3u_extinfo.find('=', current_pos)

                if key_pos == -1 or key_pos > comma_pos:
                    self.properties["name"] = m3u_extinfo[comma_pos:]
                    return True

                key = m3u_extinfo[current_pos:key_pos].strip().split(' ')[-1]
                value_start = key_pos + 1
                while m3u_extinfo[value_start] == ' ':
                    value_start += 1

                if m3u_extinfo[value_start] == '"':
                    value_start += 1
                    value_end = m3u_extinfo.index('"', value_start)
                    current_pos = value_end + 1
                else:  # Without quotes: until the next space or comma
                    space_pos = m3u_extinfo.find(' ', value_start)
                    comma_pos = m3u_extinfo.index(',', value_start)
                    value_end = comma_pos if space_pos == -1 else min(space_pos, comma_pos)
                    current_pos = value_end
                self.properties[key.lower()] = m3u_extinfo[value_start:value_end]
        except (ValueError, IndexError):  # No name, or a quote that is never closed
            return False

    def get_duration(self) -> float:
        """Seconds. A live channel has -1 or 0."""
        return self.duration

    def set_default_group_title(self, group_title) -> None:
        self.properties.setdefault("group-title", group_title)

    def get_name(self):
        return self.properties.get("name")

    def set_url(self, url):
        self.url = url

    def get_url(self):
        return self.url

    def get_group_title(self):
        return self.properties.get("group-title")

    def get_logo(self):
        return self.properties.get("tvg-logo")

    # ID to get EGP -> https://siptv.eu/howto/playlist.html -> https://siptv.eu/codes/
    def get_tvg_id(self):
        return self.properties.get("tvg-id")

class M3u:

    def __init__(self):
        self.m3u_entries = []

    def load(self, uri, http_client=None, limiter=None, should_abort=None):
        """Load a playlist from a local file or, with `http_client` (utils.httpclient.HTTPClient), from an URL.
        Returns False (and logs why) when it could not be loaded."""
        buffer_str = None
        if uri.startswith(("http://", "https://")):
            if http_client is None:
                raise ValueError("An HTTP client is needed to load a playlist from an URL")
            try:
                buffer_str = http_client.get_text(uri, limiter, should_abort)
            except HTTPError as e:
                _LOGGER.error(f"Unable to download the playlist ({e})")
        else:
            try:
                with open(uri, encoding="utf-8", errors="replace") as m3u_file:
                    buffer_str = m3u_file.read()
            except OSError as e:
                _LOGGER.error(f"Unable to read the playlist '{uri}' ({e})")

        return self.load_from_buffer(buffer_str)

    def load_from_buffer(self, buffer_str):
        if buffer_str is None:
            return False

        _LOGGER.info(f"Loading M3U ({len(buffer_str)} bytes) ...")
        watch = Stopwatch()

        lines = buffer_str.splitlines()

        if not lines or "#EXTM3U" not in lines[0]:
            _LOGGER.error("Error while parsing M3U data (#EXTM3U not found) !")
            return False

        self.clear()

        m3u_entry = None
        ignored_lines = []

        for line_number, line in enumerate(lines, start=1):
            line = line.strip()
            if line.startswith('#EXTINF:'):
                m3u_entry = M3uEntry()
                if not m3u_entry.parse_extinfo(line):
                    ignored_lines.append(line_number)
                    m3u_entry = None
            elif line.startswith('#EXTGRP:') and m3u_entry is not None:
                m3u_entry.set_default_group_title(line[len('#EXTGRP:'):].strip())
            elif not line or line.startswith('#'):
                continue  # Comments and options of other players (#EXTVLCOPT, #KODIPROP)
            elif m3u_entry is not None:
                m3u_entry.set_url(line)
                self.m3u_entries.append(m3u_entry)
                m3u_entry = None
            elif not ignored_lines or ignored_lines[-1] < line_number - 1:  # Else the URL of the line just ignored
                ignored_lines.append(line_number)

        if ignored_lines:
            _LOGGER.warning(f"M3U: {len(ignored_lines)} entries ignored, they cannot be read (First one: line {ignored_lines[0]})")
            if not self.m3u_entries:
                return False

        _LOGGER.info(f"M3U parsed in {watch} (Lines: {len(lines)}, Entries: {len(self.m3u_entries)})")
        return True

    def get_entries(self):
        return self.m3u_entries

    def clear(self):
        self.m3u_entries = []
