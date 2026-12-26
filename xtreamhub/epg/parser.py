import datetime
import logging
import xml.etree.ElementTree as ET

from .model import XMLTV_EPGChannel, XMLTV_EPGProgramme

_LOGGER = logging.getLogger(__name__)


def parse_datetime(date_str: str) -> datetime.datetime:
    """Parse the XMLTV format "YYYYMMDDhhmmss +HHMM" (the timezone is optional, UTC when missing).

    Written by hand: 10x faster than datetime.strptime(date_str, '%Y%m%d%H%M%S %z') and an EPG holds
    hundreds of thousands of dates.
    """
    tz_sec = 0
    if len(date_str) >= 20:
        tz_sec = int(date_str[16:18]) * 3600 + int(date_str[18:20]) * 60
        if date_str[15] == "-":
            tz_sec = -tz_sec

    return datetime.datetime(year=int(date_str[0:4]),
                             month=int(date_str[4:6]),
                             day=int(date_str[6:8]),
                             hour=int(date_str[8:10]),
                             minute=int(date_str[10:12]),
                             second=int(date_str[12:14]),
                             tzinfo=datetime.timezone(datetime.timedelta(seconds=tz_sec)))


def parse_xmltv(xmltv: str, override_timezone: datetime.timezone | None = None) -> dict:
    """Returns channel id -> XMLTV_EPGChannel. Raises xml.etree.ElementTree.ParseError on invalid XML.

    override_timezone: for sources that announce a wrong timezone, the hours are kept and declared in this one.
    """
    channels = {}
    ignored_programmes = 0

    for child in ET.fromstring(xmltv):
        if child.tag == "channel":
            channel_id = child.attrib.get("id")
            if not channel_id:
                continue  # Without id it can never be attached to a channel

            channel = XMLTV_EPGChannel(channel_id=channel_id)
            channels[channel_id] = channel
            for channel_child in child:
                # A tag without value keeps what is already known
                if channel_child.tag == "display-name" and channel_child.text is not None:
                    channel.display_name = channel_child.text
                elif channel_child.tag == "icon" and channel_child.attrib.get("src") is not None:
                    channel.icon = channel_child.attrib["src"]

        elif child.tag == "programme":
            channel = channels.get(child.attrib.get("channel"))
            if channel is None:
                continue  # Programme of an unknown channel

            try:
                start = parse_datetime(child.attrib["start"])
                stop = parse_datetime(child.attrib["stop"])
            except (KeyError, ValueError, IndexError):
                ignored_programmes += 1
                continue

            if override_timezone is not None:
                start = start.replace(tzinfo=override_timezone)
                stop = stop.replace(tzinfo=override_timezone)

            programme = XMLTV_EPGProgramme(datetime_start=start, datetime_stop=stop)
            channel.programmes.append(programme)
            for programme_child in child:
                if programme_child.tag == "title" and programme_child.text is not None:
                    programme.title = programme_child.text
                elif programme_child.tag == "desc" and programme_child.text is not None:
                    programme.desc = programme_child.text

    if ignored_programmes:
        _LOGGER.warning(f"XMLTV: {ignored_programmes} programme(s) with invalid dates ignored")

    return channels
