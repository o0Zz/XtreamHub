"""What XtreamHub needs from a torrent client. One subclass per program, created by factory.build_torrent_client()."""
from dataclasses import dataclass


class TorrentError(Exception):
    """The client could not be reached or refused the request. The message is short enough for a screen
    and never holds a password."""


@dataclass(frozen=True)
class TorrentStatus:
    progress: float                  # 0.0 to 1.0
    speed: int = 0                   # Bytes per second
    eta_seconds: int | None = None   # None: unknown
    note: str | None = None          # Shown instead of the speed when there is something to tell ("paused"...)


class TorrentClientBase:
    # False: get_status() is not available. A download is then only sent, its progress is not shown
    HAS_STATUS = False

    def add(self, torrent: bytes, filename: str) -> bool:
        """Add the content of a .torrent file, saved in the default folder of the client. Returns False when it already has it."""
        raise NotImplementedError("Must be implemented by Subclasses !")

    def get_status(self, infohash: str) -> TorrentStatus | None:
        """Optional (see HAS_STATUS). None: this torrent is not there."""
        raise NotImplementedError("Must be implemented by Subclasses !")

    def close(self) -> None:
        pass
