from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Title(Input):
    title: str = Field(min_length=1, max_length=180)


class Movie(Title):
    id: str = Field(pattern=r"^movie:[1-9]\d{0,9}$")
    year: str = Field(pattern=r"^\d{4}$")


class Series(Title):
    id: str = Field(pattern=r"^tv:[1-9]\d{0,9}$")
    season: int = Field(ge=0, le=9999)
    episode: int | None = Field(default=None, ge=1, le=9999)
    year: str | None = Field(default=None, max_length=4)


class Add(Input):
    releaseId: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$")
    targetId: Literal["movies", "series"]


class Control(Input):
    id: str = Field(pattern=r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
    action: Literal["start", "stop", "refresh"]


class Output(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)


class Status(Output):
    version: Literal[1]
    cpu: float
    memory: float
    uptime: float
    temp: float | None
    gpu: float | None
    total: int | None
    free: int | None
    services: dict[str, bool]
    connected: bool
    remote: str


class Target(Output):
    id: str
    label: str
    mounted: bool
    free: int | None


class Targets(Output):
    targets: list[Target]


class Release(Output):
    categoryLanguage: Literal['hun', 'eng'] | None = None
    id: str
    name: str
    kind: str
    size: int | None = None
    seeders: int | None = None
    running: bool | None = None


class Releases(Output):
    releases: list[Release]


class Job(Output):
    id: str
    name: str
    target: str
    stage: str
    media: Movie | Series
    state: str | None = None
    progress: float | None = None
    dlspeed: int | None = None
    upspeed: int | None = None
    eta: int | None = None
    uploaded: int | None = None
    ratio: float | None = None
    seeding_time: int | None = None
    size: int | None = None


class Downloads(Output):
    jobs: list[Job]


class Accepted(Output):
    accepted: Literal[True]
    id: str


class Done(Output):
    ok: Literal[True]


class Problem(BaseModel):
    code: str
    message: str
    service: str | None = None


class Error(BaseModel):
    error: Problem


class Readiness(BaseModel):
    ready: bool
    services: dict[str, bool]


class TransferControl(Control):
    action: Literal["start", "stop"]


AcquisitionAction = Literal["status", "request"]


class Acquisition(Input):
    owner: str = Field(pattern=r"^[a-f0-9]{32}$")
    id: str = Field(pattern=r"^(movie|tv):[1-9][0-9]{0,9}$")
    season: int | None = Field(default=None, ge=1, le=9999)
    confirmed: bool = False


class AcquisitionResult(Output):
    ok: Literal[True]
    acquisition: Literal["available", "pending", "requested", "partial", "new", "manual"]


class LibraryPart(Input):
    owner: str = Field(pattern=r"^[a-f0-9]{32}$")
    op: Literal["preview", "begin", "chunk", "finish", "abort"]
    rows: list[dict] | None = None
    row: dict | None = None
    dest: str | None = None
    id: str | None = None
    offset: int | None = Field(default=None, ge=0)
    data: str | None = Field(default=None, max_length=699052)
    digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class Tracker(Output):
    host: str
    dns: bool
    status: int


class Playable(Output):
    id: str
    season: int | None = None
    episode: int | None = None


class Flow(Output):
    stage: str
    total: int | None = None
    linked: int | None = None
    retry: bool | None = None
    playable: list[Playable] | None = None


class Transfer(Output):
    trackers: list[Tracker] | None = None
    flow: Flow | None = None
    uploaded: int | None = None
    ratio: float | None = None
    seeding_time: int | None = None
    eta: int | None = None
    added_on: int | None = None
    hash: str
    name: str
    state: str
    progress: float
    size: int
    dlspeed: int
    upspeed: int
    save_path: str


class Transfers(Output):
    items: list[Transfer]


class CatalogFilters(Input):
    year: str = Field(default="", pattern=r"^[0-9]{0,4}$")
    rating: str = Field(default="", pattern=r"^[0-9]{0,2}$")
    genre: str = Field(default="", pattern=r"^[0-9]{0,6}$")
    provider: str = Field(default="", pattern=r"^[0-9]{0,6}$")


class CatalogFeed(Input):
    feed: Literal["trending", "movie", "tv", "soon", "seriesSoon"] = "trending"
    query: str = Field(default="", max_length=512)
    filters: CatalogFilters | None = None


class CatalogOptions(Input):
    feed: Literal["movie", "tv"]
    options: Literal["genre", "provider"]


class CatalogTrailer(Input):
    trailer: str = Field(pattern=r"^(movie|tv):[1-9][0-9]{0,9}$")


class CatalogDetail(Input):
    detail: str = Field(pattern=r"^(movie|tv):[1-9][0-9]{0,9}$")
    upcoming: bool = False
    season: int | None = Field(default=None, ge=0, le=9999)


class Catalog(Output):
    configured: bool = False
    demo: bool = False
    offline: bool = False
    source: str | None = None
    cards: list[dict] | None = None
    info: dict | None = None
    filterOptions: list[dict] | None = None
    video: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{11}$")
    episodes: list[dict] | None = None
    premiere: str | None = None
    local: bool | None = None
    next: dict | None = None
    last: dict | None = None
    seasons: list[dict] | None = None
    warning: str | None = None
    error: str | None = None


class Jellyfin(Input):
    action: Literal["libraryUpload", "personal", "profile", "login", "check", "cancelLogin", "logout", "selectProfile",
                    "overview", "browse", "nowPlaying", "seriesInventory", "discoverIds",
                    "poster", "favorite", "episodes", "subtitle", "playItem", "progress",
                    "cast", "storage", "importAccess", "serverStatus", "webosOnline", "refresh"]
    input: dict = Field(default_factory=dict)


class Coordinates(Input):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Weather(Input):
    action: Literal["search", "current"]
    input: Coordinates | str


class RemoteCommand(Input):
    kind: Literal["catalog", "key", "volume", "input", "launch"]
    value: str | int | None = None


class Television(Input):
    action: Literal["paired", "status", "discover", "serverStatus", "jellyfin", "jellyfinAddress",
                    "netflix", "off", "wake", "pair", "up", "down", "mute", "sound", "openMedia"] | RemoteCommand
    ip: str | None = None
    mac: str | None = None
    mediaUrl: str | None = None
