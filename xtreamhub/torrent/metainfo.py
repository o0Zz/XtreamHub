"""What a .torrent file says about its content, read without any dependency (bencode, BEP 3)."""
import os

from ..utils.filenameparser import VIDEO_EXTENSIONS


def _decode(data: bytes, start: int):
    """Returns the value that starts there (int, bytes, list or dict) and where the next one starts."""
    kind = data[start:start + 1]
    if kind == b"i":
        end = data.index(b"e", start)
        return int(data[start + 1:end]), end + 1
    if kind in (b"l", b"d"):
        values = []
        start += 1
        while data[start:start + 1] != b"e":
            value, start = _decode(data, start)
            values.append(value)
        return (values if kind == b"l" else dict(zip(values[::2], values[1::2], strict=True))), start + 1

    colon = data.index(b":", start)
    end = colon + 1 + int(data[start:colon])
    if not colon < end <= len(data):
        raise ValueError("text longer than the file")
    return data[colon + 1:end], end


def is_video_name(name: str) -> bool:
    return os.path.splitext(name)[1].lower() in VIDEO_EXTENSIONS


def main_video_name(torrent: bytes) -> str | None:
    """File name, without folder, of the biggest video of a .torrent. None: no video in it, or not a .torrent."""
    try:
        info = _decode(torrent, 0)[0][b"info"]
        if b"files" in info:
            files = [(file[b"length"], (file.get(b"path.utf-8") or file[b"path"])[-1]) for file in info[b"files"]]
        else:
            files = [(info[b"length"], info.get(b"name.utf-8") or info[b"name"])]
        videos = [(size, name.decode("utf-8", "replace")) for size, name in files]
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        return None

    videos = [video for video in videos if is_video_name(video[1])]
    return max(videos)[1] if videos else None
