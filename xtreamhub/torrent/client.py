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


@dataclass(frozen=True)
class TorrentFile:
    paths: tuple[str, ...]           # Where it may be, best first: a client can move or rename it once finished
    folders: tuple[str, ...]         # The folders of the client these paths are in
    size: int
    first_piece: int
    last_piece: int
    aligned: bool                    # Its first byte is the first one of first_piece


class TorrentClientBase:
    # False: get_status() is not available. A download is then only sent, its progress is not shown
    HAS_STATUS = False
    # False: get_files(), get_pieces() and prefer_order() are not available. A download is then not played before its end.
    # True needs HAS_STATUS
    HAS_FILES = False

    def add(self, torrent: bytes, filename: str) -> bool:
        """Add the content of a .torrent file, saved in the default folder of the client. Returns False when it already has it.
        A client that HAS_FILES downloads it in the order of prefer_order()."""
        raise NotImplementedError("Must be implemented by Subclasses !")

    def get_status(self, infohash: str) -> TorrentStatus | None:
        """Optional (see HAS_STATUS). None: this torrent is not there."""
        raise NotImplementedError("Must be implemented by Subclasses !")

    def get_files(self, infohash: str) -> list[TorrentFile]:
        """Optional (see HAS_FILES)."""
        raise NotImplementedError("Must be implemented by Subclasses !")

    def get_pieces(self, infohash: str) -> tuple[int, bytes]:
        """Optional (see HAS_FILES). Size of a piece, and one byte per piece: 1 when it is downloaded, else 0."""
        raise NotImplementedError("Must be implemented by Subclasses !")

    def prefer_order(self, infohash: str) -> None:
        """Optional (see HAS_FILES). Download from the start to the end, the ends of the files first: players read them first."""
        raise NotImplementedError("Must be implemented by Subclasses !")

    def close(self) -> None:
        pass
