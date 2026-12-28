"""A video, generated live by ffmpeg, that shows a text the application changes while it plays.

Published as a fake movie so a player can follow an action (refresh of the library, later a download): opening
the stream starts the action, the text shows its progress, then the result. The stream ends a few seconds after
the action is done.

ffmpeg draws the text of a small file on a black frame (drawtext with reload=1 reads it again every frame) and
writes a fragmented MP4 to its standard output: the application only rewrites the file. Fragmented MP4 is the format
that both web browsers (no MPEG-TS there) and IPTV players read while it is being made.
"""
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from http import HTTPStatus

from xtreamcodeserver.interfaces.stream import IXTreamCodeStream

_LOGGER = logging.getLogger(__name__)

# Extension to publish these videos with
EXTENSION = "mp4"

# A player opens a movie several times to play it once (probe, retries): the opens that follow each other in
# less than this delay join the same session instead of starting the action again
REUSE_SECONDS = 15.0
# The result stays on screen this long once the action is done, then the stream ends
LINGER_SECONDS = 20.0
# Video sent at once when the stream opens. A player shows nothing before it has buffered several seconds: made in
# real time only, a short message was over before its first image. The text on screen is late by as much.
BURST_SECONDS = 10
# An action over in less than this delay shows its result from the first image
QUICK_RESULT_SECONDS = 2.0
# Safety net: a session that never ends (stuck action) stops the stream after this delay
MAX_SECONDS = 600.0
# How often the text is asked to the session
UPDATE_SECONDS = 0.5

# Fonts tried when the configuration names none (Alpine font-dejavu, Debian fonts-dejavu, Windows)
FONT_CANDIDATES = (
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
)


class MessageSession:
    """What a LiveMessageStream shows: the progress of one action. Called from the stream threads."""

    def wait(self, timeout: float) -> bool:
        """Wait for the end of an action that is usually quick. Returns is_done(). Default: no wait."""
        return self.is_done()

    def text(self) -> str:
        raise NotImplementedError("Must be implemented by Subclasses !")

    def is_done(self) -> bool:
        raise NotImplementedError("Must be implemented by Subclasses !")


def find_font(font_file: str | None = None) -> str | None:
    """`font_file` when given, else the first font found on the system, else None (ffmpeg default font)."""
    if font_file:
        return font_file
    return next((candidate for candidate in FONT_CANDIDATES if os.path.isfile(candidate)), None)


def _escape_filter_value(value: str) -> str:
    """A path as a value of a drawtext option (':' separates the options, Windows drive letters have one)."""
    return value.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def build_command(ffmpeg: str, text_file: str, font_file: str | None) -> list:
    """ffmpeg command writing to stdout, in real time after a first burst, a black 720p video showing the text of `text_file`."""
    drawtext = [f"textfile='{_escape_filter_value(text_file)}'", "reload=1", "expansion=none",
                "fontcolor=white", "fontsize=40", "line_spacing=16", "x=(w-text_w)/2", "y=(h-text_h)/2"]
    if font_file:
        drawtext.insert(0, f"fontfile='{_escape_filter_value(font_file)}'")

    real_time = ["-re", "-readrate_initial_burst", str(BURST_SECONDS)]
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
            *real_time, "-f", "lavfi", "-i", "color=c=black:s=1280x720:r=10",
            *real_time, "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
            "-vf", "drawtext=" + ":".join(drawtext),
            # zerolatency: every frame leaves at once, the player sees the text change when it changes
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage,zerolatency", "-pix_fmt", "yuv420p", "-g", "10",
            "-c:a", "aac", "-b:a", "64k",
            # One fragment per key frame, so per second. No index at the end: the header leaves first
            "-movflags", "frag_keyframe+empty_moov+default_base_moof", "-flush_packets", "1", "-f", "mp4", "pipe:1"]


class _SessionStarter:
    """Starts a session on open, or hands the one in progress. Shared by a LiveMessageStream and its clones."""

    def __init__(self, start_session, reuse_seconds: float, clock):
        self.m_start_session = start_session
        self.m_reuse_seconds = reuse_seconds
        self.m_clock = clock
        self.m_lock = threading.Lock()
        self.m_session = None
        self.m_started = None

    def get(self) -> MessageSession:
        with self.m_lock:
            now = self.m_clock()
            recent = self.m_started is not None and now - self.m_started < self.m_reuse_seconds
            if self.m_session is None or (self.m_session.is_done() and not recent):
                self.m_session = self.m_start_session()
                self.m_started = now
            return self.m_session


class LiveMessageStream(IXTreamCodeStream):
    """Calls `start_session()` when a player opens it (see _SessionStarter) and shows the text of the session live.

    start_session: callable returning a MessageSession. It starts the action and must return at once.
    """

    def __init__(self, start_session, name: str = "message", ffmpeg: str = "ffmpeg", font_file: str | None = None,
                 reuse_seconds: float = REUSE_SECONDS, linger_seconds: float = LINGER_SECONDS, max_seconds: float = MAX_SECONDS,
                 update_seconds: float = UPDATE_SECONDS, clock=time.monotonic):
        self.m_name = name
        self.m_ffmpeg = ffmpeg
        self.m_font_file = find_font(font_file)
        self.m_linger_seconds = linger_seconds
        self.m_max_seconds = max_seconds
        self.m_update_seconds = update_seconds
        self.m_clock = clock
        self.m_starter = _SessionStarter(start_session, reuse_seconds, clock)
        self.m_uri = f"livemessage://{name}"
        self.__reset()

    def __reset(self) -> None:
        self.m_process = None
        self.m_text_file = None
        self.m_updater = None
        self.m_closing = threading.Event()
        self.m_end_of_stream = False

    def clone(self) -> "LiveMessageStream":
        # The server serves a clone per request: it shares the session in progress, not the ffmpeg process
        clone = LiveMessageStream.__new__(LiveMessageStream)
        clone.__dict__.update({key: value for key, value in self.__dict__.items()})
        clone.__reset()
        return clone

    def get_uri(self) -> str:
        return self.m_uri

    def set_uri(self, uri: str) -> None:
        self.m_uri = uri

    def is_open_harmless(self) -> bool:
        return False  # It starts the action: a player that only asks the headers must not

    def is_available(self) -> bool:
        return shutil.which(self.m_ffmpeg) is not None

    def open(self, http_req_path: str, http_req_headers: dict) -> bool:
        session = self.m_starter.get()
        session.wait(QUICK_RESULT_SECONDS)

        fd, self.m_text_file = tempfile.mkstemp(prefix="xtreamhub-", suffix=".txt")
        os.close(fd)
        self.__write_text(session.text())

        try:
            self.m_process = subprocess.Popen(build_command(self.m_ffmpeg, self.m_text_file, self.m_font_file),
                                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as e:
            _LOGGER.error(f"{self.m_name}: unable to start ffmpeg '{self.m_ffmpeg}' ({type(e).__name__}), is it installed?")
            self.__remove_text_file()
            return False

        self.m_updater = threading.Thread(target=self.__update, args=(session,), name=f"LiveMessage-{self.m_name}", daemon=True)
        self.m_updater.start()
        return True

    def is_opened(self) -> bool:
        return self.m_process is not None

    def is_end_of_stream(self) -> bool:
        return self.m_end_of_stream

    def read_chunk(self, chunk_size: int = 8192) -> bytes:
        if self.m_process is None:
            return None
        data = self.m_process.stdout.read1(chunk_size)
        if not data:
            self.m_end_of_stream = True
        return data

    def close(self) -> None:
        self.m_closing.set()
        process = self.m_process
        if process is not None:
            self.__stop_process(process)
        if self.m_updater is not None:
            self.m_updater.join(timeout=5)
        self.m_process = None
        self.__remove_text_file()

    def get_http_headers(self) -> dict:
        return {"content-type": "video/mp4"}

    def get_http_status_code(self) -> HTTPStatus:
        return HTTPStatus.OK

    def __update(self, session: MessageSession) -> None:
        """Updater thread: copies the text of the session to the file ffmpeg reads, ends the video when it is time."""
        opened = self.m_clock()
        done_since = None
        text = None
        while not self.m_closing.wait(self.m_update_seconds):
            new_text = session.text()
            if new_text != text and self.__write_text(new_text):
                text = new_text

            now = self.m_clock()
            if done_since is None and session.is_done():
                done_since = now
            if (done_since is not None and now - done_since >= self.m_linger_seconds) or now - opened >= self.m_max_seconds:
                # ffmpeg ends: read_chunk() sees the end of its output, the player the end of the video
                self.__stop_process(self.m_process)
                return

    def __write_text(self, text: str) -> bool:
        """Replaces the file at once: ffmpeg never reads half a text. False when it could not (retried later)."""
        temporary = self.m_text_file + ".tmp"
        try:
            # "\n" only: ffmpeg draws a "\r" as one more line break
            with open(temporary, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
            os.replace(temporary, self.m_text_file)
            return True
        except OSError:
            # Windows refuses to replace a file ffmpeg is reading at that moment
            return False

    @staticmethod
    def __stop_process(process) -> None:
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()

    def __remove_text_file(self) -> None:
        for path in (self.m_text_file, self.m_text_file and self.m_text_file + ".tmp"):
            if path:
                try:
                    os.remove(path)
                except OSError:
                    pass
        self.m_text_file = None
