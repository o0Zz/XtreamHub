import logging
import os
import threading

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer
from xtreamcodeserver.stream.filesystemstream import XTreamCodeFileSystemStream

from ..media import MediaBase, MediaType
from ..utils.filenameparser import VIDEO_EXTENSIONS, FileNameParser
from .base import ProviderBase, ProviderError, metadata_from_name

_LOGGER = logging.getLogger(__name__)


def is_video(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in VIDEO_EXTENSIONS


class _RefreshOnChange(FileSystemEventHandler):
    def __init__(self, provider):
        self.m_provider = provider

    def __refresh(self, event):
        _LOGGER.debug(f"Monitor event => {event}")
        if event.is_directory or is_video(os.fsdecode(event.src_path)) or is_video(os.fsdecode(event.dest_path or "")):
            self.m_provider.force_refresh()

    def on_created(self, event):
        self.__refresh(event)

    def on_deleted(self, event):
        self.__refresh(event)

    def on_moved(self, event):
        self.__refresh(event)


class ProviderFilesystem(ProviderBase):
    """Video files of a folder (recursive), the other files are ignored.

    Reloaded when the system reports that a file appeared, disappeared or was renamed, and on force_refresh().
    The system does not report every change (network share, change made outside a container), so the folder
    is also listed every `refresh_period_seconds`: it is reloaded only when that listing differs from the
    one published.
    """

    def __init__(self, name, uri, filters, metadata_resolver, refresh_period_seconds, onrefresh_done_cb):
        _LOGGER.info(f"Loading media_provider filesystem => {uri}")
        self.m_uri = uri
        self.m_observer = None
        self.m_files = []  # (path, modification time) of the refresh in progress
        self.m_published_files = None
        self.m_reload_requested = threading.Event()
        ProviderBase.__init__(self, name, filters, metadata_resolver, refresh_period_seconds, onrefresh_done_cb)

    def start(self):
        try:
            self.m_observer = Observer()
            self.m_observer.schedule(_RefreshOnChange(self), self.m_uri, recursive=True)
            self.m_observer.start()
        except Exception:
            # Typically a folder that does not exist (yet): the periodic refresh still works
            _LOGGER.exception(f"Unable to watch: {self.m_uri}")
            self.m_observer = None

        return ProviderBase.start(self)

    def stop(self):
        ProviderBase.stop(self)
        if self.m_observer is not None:
            self.m_observer.stop()
            self.m_observer.join()
            self.m_observer = None

    def force_refresh(self) -> None:
        # Asked for (watcher, player): reload even when the listing did not change, a metadata may be found now
        self.m_reload_requested.set()
        ProviderBase.force_refresh(self)

    def refresh(self) -> None:
        requested = self.m_reload_requested.is_set()
        self.m_reload_requested.clear()

        files = self.__list_files()
        if not requested and files == self.m_published_files:
            _LOGGER.debug(f"{self.m_name}: no change in {self.m_uri}")
            return

        self.m_files = files
        ProviderBase.refresh(self)
        self.m_published_files = files

    def __list_files(self) -> list:
        if not os.path.isdir(self.m_uri):
            raise ProviderError(f"folder not found: {self.m_uri}")

        listed = []
        for root, _dirs, filenames in sorted(os.walk(self.m_uri)):
            for filename in sorted(filenames):
                self._check_not_stopped()
                if not is_video(filename):
                    continue

                fullpath = os.path.join(root, filename)
                try:
                    listed.append((fullpath, os.path.getmtime(fullpath)))
                except OSError:
                    continue  # Deleted while we were listing

        return listed

    def _reload(self):
        _LOGGER.info(f"Refreshing media_provider filesystem => {self.m_uri}")

        media_list = []
        for fullpath, modification_time in self.m_files:
            root, filename = os.path.split(fullpath)
            name_info = FileNameParser(FileNameParser.splitext(filename)[0], os.path.basename(root))

            metadata = metadata_from_name(name_info, filename)
            metadata.added_timestamp = modification_time
            media_type = MediaType.Serie if name_info.is_serie() else MediaType.Movie

            media_list.append(MediaBase(XTreamCodeFileSystemStream(os.path.abspath(fullpath)), media_type, metadata))

        return media_list
