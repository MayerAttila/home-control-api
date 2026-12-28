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


class Transfer(Output):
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
