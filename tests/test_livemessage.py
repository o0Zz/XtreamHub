import os
import shutil
import time

import pytest

from xtreamhub.streams.livemessage import LiveMessageStream, MessageSession, build_command, find_font

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class Session(MessageSession):
    def __init__(self, texts=("working",), done=False):
        self.texts = list(texts)
        self.done = done

    def text(self):
        return self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]

    def is_done(self):
        return self.done


def test_command_escapes_the_paths_given_to_drawtext():
    command = build_command("ffmpeg", "C:\\Temp\\status.txt", "C:/Windows/Fonts/arial.ttf")

    drawtext = command[command.index("-vf") + 1]
    assert drawtext.startswith("drawtext=fontfile='C\\:/Windows/Fonts/arial.ttf':textfile='C\\:/Temp/status.txt':reload=1")
    assert "expansion=none" in drawtext  # A "42 %" is shown as is
    assert command[-3:] == ["-f", "mp4", "pipe:1"]
    assert command.count("-readrate_initial_burst") == 2  # Video and sound: fills the buffer of the player at once
    assert "fontfile" not in build_command("ffmpeg", "/tmp/status.txt", None)[command.index("-vf") + 1]


@needs_ffmpeg
def test_a_quick_action_shows_its_result_from_the_first_image():
    class QuickSession(Session):
        def wait(self, timeout):
            self.done, self.texts = True, ["Added to download"]
            return True

    stream = LiveMessageStream(QuickSession, linger_seconds=20)
    assert stream.open("/movie/x", {}) is True
    try:
        with open(stream.m_text_file, encoding="utf-8") as text:
            assert text.read() == "Added to download"
    finally:
        stream.close()


def test_font_of_the_configuration_first():
    assert find_font("/my/font.ttf") == "/my/font.ttf"


def test_players_opening_together_follow_the_same_session():
    clock = Clock()
    started = []

    def start():
        started.append(Session())
        return started[-1]

    stream = LiveMessageStream(start, clock=clock, reuse_seconds=15)
    starter = stream.clone().m_starter  # Clones share the session in progress

    first = starter.get()
    clock.now = 10
    assert stream.m_starter.get() is first  # Probe then playback: one action
    clock.now = 60
    assert starter.get() is first  # Not done yet: a late player follows it

    first.done = True
    assert starter.get() is not first  # Done and old: a new open is a new request
    assert len(started) == 2


def test_open_fails_cleanly_without_ffmpeg(tmp_path, caplog):
    stream = LiveMessageStream(Session, ffmpeg=str(tmp_path / "no-ffmpeg"))

    assert stream.open("/movie/x", {}) is False
    assert stream.m_text_file is None
    assert "unable to start ffmpeg" in caplog.text


@needs_ffmpeg
def test_video_shows_the_session_then_ends_after_it_is_done():
    session = Session(texts=["Refreshing... 1 s", "Refreshing... 2 s", "Refresh completed"])
    stream = LiveMessageStream(lambda: session, linger_seconds=0.5, update_seconds=0.1).clone()

    assert stream.open("/movie/x", {}) is True
    text_file = stream.m_text_file
    try:
        assert stream.get_http_headers() == {"content-type": "video/mp4"}
        data = b""
        deadline = time.monotonic() + 20
        while not stream.is_end_of_stream() and time.monotonic() < deadline:
            data += stream.read_chunk(65536)
            if len(data) > 0 and not session.done and time.monotonic() > deadline - 18:
                session.done = True  # About 2 s of video, then the result for linger_seconds
    finally:
        stream.close()

    assert stream.is_end_of_stream()
    assert len(data) > 1000 and data[4:8] == b"ftyp" and b"moof" in data  # Fragmented MP4: web browsers do not play MPEG-TS
    assert not os.path.exists(text_file)
