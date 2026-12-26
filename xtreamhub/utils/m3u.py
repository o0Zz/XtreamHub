import logging

from .httpclient import HTTPError
from .stopwatch import Stopwatch

_LOGGER = logging.getLogger(__name__)

class M3uEntry:

    def __init__(self):
        self.url = None
        self.properties = {}

    def parse_extinfo(self, m3u_extinfo):
        ##EXTINF:-1 key1="value1" key2="value2", name
        try:
            self.properties = {}
            current_pos = 0

            while True:
                comma_pos = m3u_extinfo.index(',', current_pos) + 1
                key_pos = m3u_extinfo.find('=', current_pos)

                if  (key_pos == -1) or (key_pos > comma_pos):
                    if comma_pos != -1:
                        self.properties["name"] = m3u_extinfo[comma_pos:]
                    break

                key = m3u_extinfo[current_pos:key_pos].strip().split(' ')[-1]
                value_start = m3u_extinfo.index( '"', current_pos ) + 1
                value_end = m3u_extinfo.index( '"', value_start)
                self.properties[key.lower()] = m3u_extinfo[value_start:value_end]
                current_pos = value_end + 1

        except AttributeError as e:
            _LOGGER.error(f"M3u file parse AttributeError: {e}")
            return False
        except Exception as ex:
            _LOGGER.exception(f"M3u file parse Exception: {ex}")
            _LOGGER.error(f"M3u file parse Exception: {ex}")
            return False

        return True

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

    def is_valid(self):
        return len(self.properties) > 0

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
                with open(uri, encoding="utf-8") as m3u_file:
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
            _LOGGER.error("Error while parsin M3U data (#EXTM3U not found) !")
            return False

        self.clear()

        m3u_entry = None
        m3u_line_num = 0

        for line in lines:
            m3u_line_num = m3u_line_num + 1
            if line.startswith('#EXTM3U'):
               continue

            if len(line) == 0:
                continue

            if line.startswith('#EXTINF:'):
                m3u_entry = M3uEntry()
                if not m3u_entry.parse_extinfo(line):
                    _LOGGER.error("Unable to parse M3U (Line: %d)" % (m3u_line_num))
                    return False

                continue

            if m3u_entry is None:
                _LOGGER.error("Incorrect M3U, expecting #EXTINF before URL (Line: %d)" % (m3u_line_num))
                return False

            if m3u_entry.is_valid():
                m3u_entry.set_url(line)
                self.m3u_entries.append(m3u_entry)
                m3u_entry = None

        _LOGGER.info(f"M3U parsed in {watch} (Lines: {m3u_line_num}, Entries: {len(self.m3u_entries)})")
        return True

    def get_entries(self):
        return self.m3u_entries

    def clear(self):
        self.m3u_entries = []
