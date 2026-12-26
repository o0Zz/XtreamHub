import datetime
from dataclasses import dataclass, field


@dataclass
class XMLTV_EPGProgramme:
    datetime_start: datetime.datetime
    datetime_stop: datetime.datetime
    title: str = ""
    desc: str = ""


@dataclass
class XMLTV_EPGChannel:
    channel_id: str = ""
    display_name: str = ""
    icon: str = ""
    programmes: list = field(default_factory=list)   # XMLTV_EPGProgramme, in the order of the source
