"""Translation of the application model (groups of media) into what the XTreamCode server publishes.

Pure functions: no thread, no global, no network. The result is handed over to the server in one call so a
client never sees a half built catalog.
"""
import logging
import zlib

from xtreamcodeserver.entry.entry import XTREAMCODE_ID_MAX_VALUE, XTreamCodeEntry

from xtreamcodeserver import (
    XTreamCodeCategory,
    XTreamCodeEPGChannel,
    XTreamCodeEPGProgramme,
    XTreamCodeEpisode,
    XTreamCodeLive,
    XTreamCodeSeason,
    XTreamCodeSerie,
    XTreamCodeType,
    XTreamCodeVod,
)

from ..streams.livemessage import EXTENSION
from ..media import MediaType

_LOGGER = logging.getLogger(__name__)

_XTREAMCODE_TYPE = {
    MediaType.Live: XTreamCodeType.LIVE,
    MediaType.Movie: XTreamCodeType.VOD,
    MediaType.Serie: XTreamCodeType.SERIE,
}


def _with_age(name: str, metadata) -> str:
    """The age goes last: players sort by name."""
    return f"{name} [{metadata.age}+]" if metadata.age else name


def build_live(media) -> XTreamCodeLive:
    metadata = media.get_metadata()
    return XTreamCodeLive(name=metadata.filename,
                          stream=media.get_stream(),
                          epg_channel_id=metadata.epg_channel_id,
                          icon_url=metadata.cover_url)


def build_vod(media, show_age: bool = False) -> XTreamCodeVod:
    metadata = media.get_metadata()
    vod = XTreamCodeVod(name=_with_age(metadata.filename, metadata) if show_age else metadata.filename,
                        # Without the age: players keep their favourites by id
                        vod_id=XTreamCodeEntry(metadata.filename, XTreamCodeType.VOD).get_entry_id(),
                        extension=metadata.extension,
                        stream=media.get_stream(),
                        cover_url=metadata.cover_url,
                        description=metadata.description)
    vod.set_rate(metadata.rate)
    vod.set_release_date(metadata.release_date)
    vod.set_duration_seconds(metadata.duration_s)
    vod.set_director(metadata.director)
    vod.set_actors(metadata.actors)
    vod.set_genres(metadata.genres_str)
    vod.set_added_timestamp(metadata.added_timestamp)
    vod.set_backdrop_url(metadata.backdrop_url)
    return vod


def build_episode(media) -> XTreamCodeEpisode:
    metadata = media.get_metadata()
    # The file name is used rather than the episode title: titles are often the same
    # for every episode of a serie ("Episode 1", "Episode 2", ...)
    episode = XTreamCodeEpisode(episode_number=metadata.episode,
                                name=metadata.filename,
                                extension=metadata.extension,
                                stream=media.get_stream(),
                                cover_url=metadata.cover_url,
                                description=metadata.description)
    episode.set_rate(metadata.rate)
    episode.set_release_date(metadata.release_date)
    episode.set_duration_seconds(metadata.duration_s)
    episode.set_director(metadata.director)
    episode.set_actors(metadata.actors)
    episode.set_genres(metadata.genres_str)
    episode.set_added_timestamp(metadata.added_timestamp)
    return episode


def _add_serie_episode(category: XTreamCodeCategory, media, show_age: bool) -> None:
    metadata = media.get_metadata()
    if metadata.season is None or metadata.episode is None:
        raise ValueError("serie without season or episode number")

    episode = build_episode(media)  # Built first: nothing is added to the category when the episode is invalid

    serie = XTreamCodeSerie(name=_with_age(metadata.title, metadata) if show_age else metadata.title,
                            serie_id=XTreamCodeSerie(metadata.title).get_entry_id(),  # Without the age, as a movie
                            cover_url=metadata.cover_url, description=metadata.description)
    if serie not in category:
        category.add_entry(serie)
    serie = category[serie]

    season = XTreamCodeSeason(season_number=metadata.season, name=metadata.title, cover_url=metadata.cover_url, description=metadata.description)
    if season not in serie:
        serie.add_season(season)

    serie[season].add_episode(episode)


def _category_name(group, media):
    return group.get_category_name() or media.get_metadata().category


def _category_id(name: str, category_type, types_by_name: dict):
    """The id the library derives from a category name ignores its type, so "Kids" movies and "Kids" series
    would be one category and the second type would be rejected. The first type (VOD, LIVE, SERIE order) keeps
    the default id (None), the others get one derived from the name and the type.
    Stable from one refresh to the next: clients keep their favorites."""
    if category_type == min(types_by_name[name]):
        return None
    return zlib.crc32(f"{name}#{category_type}".encode()) & XTREAMCODE_ID_MAX_VALUE


def build_categories(groups, all_groups=None, show_age: bool = False) -> tuple[dict, int]:
    """Build the categories published by the server.

    groups: iterable of objects with get_category_name() and get_media_list().
    all_groups: every group of the application when `groups` is only what some users see: a category then has the
    same id for everybody.
    show_age: the age goes after the names of the movies and series, when it is known.
    Returns (categories by id, count of media published).
    """
    # Snapshot: groups can be refreshed by another thread while the catalog is built
    medias = [(group, media) for group in groups for media in group.get_media_list()]

    named_medias = medias if all_groups is None else [(group, media) for group in all_groups for media in group.get_media_list()]

    types_by_name = {}
    for group, media in named_medias:
        category_type = _XTREAMCODE_TYPE.get(media.get_type())
        category_name = _category_name(group, media)
        if category_type is not None and category_name:
            types_by_name.setdefault(category_name, set()).add(category_type)

    categories = {}
    published_count = 0

    for group, media in medias:
        metadata = media.get_metadata()

        category_type = _XTREAMCODE_TYPE.get(media.get_type())
        if category_type is None:
            _LOGGER.warning(f"Ignoring media of unknown type: {media}")
            continue

        category_name = _category_name(group, media)
        if not category_name:
            continue

        category = categories.get((category_name, category_type))
        if category is None:
            category = XTreamCodeCategory(name=category_name, category_type=category_type, category_id=_category_id(category_name, category_type, types_by_name))
            categories[(category_name, category_type)] = category

        try:
            if media.get_type() == MediaType.Live:
                category.add_entry(build_live(media))
            elif media.get_type() == MediaType.Movie:
                category.add_entry(build_vod(media, show_age))
            else:
                _add_serie_episode(category, media, show_age)
        except Exception as e:
            # A broken media must never prevent the rest of the catalog from being published
            _LOGGER.error(f"Unable to publish '{metadata.filename}' in category '{category_name}', ignoring it ({type(e).__name__}: {e})")
            continue

        published_count += 1

    # Categories that only received broken media are not published
    return {category.get_entry_id(): category for category in categories.values() if len(category) > 0}, published_count


REFRESH_NAME = "Refresh"
REFRESH_DESCRIPTION = "Play to reload every source of the library now: the video shows the progress, then the result."
# Players load covers by themselves, from an absolute address: the file of the public repository
REFRESH_COVER_URL = "https://raw.githubusercontent.com/o0Zz/XtreamHub/main/assets/refresh.png"


def add_refresh_entry(categories: dict, category_name: str, stream) -> None:
    """Add the "Refresh" movie to the movie category `category_name` (categories: as build_categories returns them),
    created when no group publishes it."""
    category = next((category for category in categories.values()
                     if category.get_name() == category_name and category.get_type() == XTreamCodeType.VOD), None)
    if category is None:
        category = XTreamCodeCategory(name=category_name, category_type=XTreamCodeType.VOD)
        if category.get_entry_id() in categories:
            # A live or serie category has this name, so the id derived from the name (see _category_id)
            category = XTreamCodeCategory(name=category_name, category_type=XTreamCodeType.VOD,
                                          category_id=zlib.crc32(f"{category_name}#{XTreamCodeType.VOD}".encode()) & XTREAMCODE_ID_MAX_VALUE)
        categories[category.get_entry_id()] = category
    category.add_entry(XTreamCodeVod(name=REFRESH_NAME, extension=EXTENSION, stream=stream, cover_url=REFRESH_COVER_URL,
                                     description=REFRESH_DESCRIPTION))


def build_epg_channels(xmltv_channels) -> list[XTreamCodeEPGChannel]:
    """xmltv_channels: iterable of XMLTV_EPGChannel."""
    epg_channels = []
    for xmltv_channel in xmltv_channels:
        epg_channel = XTreamCodeEPGChannel(xmltv_channel.channel_id, xmltv_channel.display_name, xmltv_channel.icon)
        for programme in xmltv_channel.programmes:
            epg_channel.add_programme(XTreamCodeEPGProgramme(datetime_start=programme.datetime_start, datetime_stop=programme.datetime_stop,
                                                             title=programme.title, desc=programme.desc))
        epg_channels.append(epg_channel)
    return epg_channels
