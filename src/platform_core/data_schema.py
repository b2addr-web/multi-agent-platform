"""Validation and lineage for the hub's weekly business schema."""

import re
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .business import WeeklyRow
from .mcp_sources import SourceId

MAX_ROWS = 1000
MAX_COLS = 32
MAX_FILE = 4 * 1024 * 1024
MAX_NETWORK = 512 * 1024
MAX_NUMBER = 10**12


class Domain(StrEnum):
    SALES = "sales"
    FINANCE = "finance"
    MARKETING = "marketing"


METRICS = {
    Domain.SALES: ("orders", "revenue_halalas"),
    Domain.FINANCE: ("operating_cost_halalas",),
    Domain.MARKETING: ("campaign_spend_halalas", "conversions"),
}
COMMON = ("record_id", "date", "currency")
ALIASES = {
    "record_id": ("id", "row_id"),
    "date": ("day", "week", "period"),
    "currency": ("ccy", "currency_code"),
    "orders": ("order_count",),
    "revenue_halalas": ("sales_halalas",),
    "operating_cost_halalas": ("cost_halalas",),
    "campaign_spend_halalas": ("ad_spend_halalas",),
    "conversions": ("conversion_count",),
}
_FIELD = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,63}")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_ENV = re.compile(r"[A-Z][A-Z0-9_]{0,63}")


class HubError(ValueError):
    """Only fixed codes should cross user-facing boundaries."""


class SourceSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: SourceId
    kind: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]
    domain: Domain
    columns: dict[str, str] = Field(default_factory=dict)
    path: str | None = None
    sheet: str | None = None
    table: str | None = None
    url: str | None = None
    tool: str | None = None
    token_env: str | None = None
    pg_host: str | None = None
    pg_port: Annotated[int, Field(ge=1, le=65535)] = 5432
    pg_database: str | None = None
    pg_user_env: str | None = None
    pg_password_env: str | None = None

    @model_validator(mode="after")
    def mapping_shape(self) -> "SourceSpec":
        fields = set(COMMON + METRICS[self.domain])
        if (
            not self.columns.keys() <= fields
            or len(set(self.columns.values())) != len(self.columns)
            or any(not _FIELD.fullmatch(value) for value in self.columns.values())
        ):
            raise ValueError("Invalid column mapping")
        for env in (self.token_env, self.pg_user_env, self.pg_password_env):
            if env is not None and not _ENV.fullmatch(env):
                raise ValueError("Invalid credential variable name")
        return self


class HubSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: SourceId
    week: str
    root: str = "."
    allowed_origins: Annotated[list[str], Field(max_length=12)] = Field(default_factory=list)
    timeout_seconds: Annotated[float, Field(gt=0, le=10, allow_inf_nan=False)] = 4
    sources: Annotated[list[SourceSpec], Field(min_length=1, max_length=12)]

    @model_validator(mode="after")
    def validate_merge(self) -> "HubSettings":
        if len({source.id for source in self.sources}) != len(self.sources):
            raise ValueError("Source IDs must be unique")
        if self.id in {source.id for source in self.sources} or iso_week(self.week) != self.week:
            raise ValueError("Invalid merge ID or week")
        return self


@dataclass(frozen=True)
class Tabular:
    headers: tuple[str, ...]
    rows: tuple[dict[str, object], ...]


class Issue(BaseModel):
    code: str
    field: str | None = None
    row: int | None = None


class Quality(BaseModel):
    source_id: SourceId
    kind: str
    domain: Domain
    rows: int = 0
    columns: int = 0
    mapping: dict[str, str] = Field(default_factory=dict)
    field_types: dict[str, str] = Field(default_factory=dict)
    suggestions: dict[str, str] = Field(default_factory=dict)
    issues: list[Issue] = Field(default_factory=list)
    issue_count: int = 0

    def note(self, code: str, field: str | None = None, row: int | None = None) -> None:
        self.issue_count += 1
        if len(self.issues) < 64:
            self.issues.append(Issue(code=code, field=field, row=row))


@dataclass(frozen=True)
class Record:
    identity: str
    row: int
    values: dict[str, int] | None


def iso_week(value: object) -> str:
    if isinstance(value, datetime):
        day = value.date()
    elif isinstance(value, date):
        day = value
    elif isinstance(value, str) and re.fullmatch(r"\d{4}-W\d{2}", value):
        day = date.fromisocalendar(int(value[:4]), int(value[-2:]), 1)
    elif isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        day = date.fromisoformat(value)
    else:
        raise ValueError("Invalid date")
    year, week, _ = day.isocalendar()
    return f"{year:04}-W{week:02}"


def tabular(value: Any) -> Tabular:
    if not isinstance(value, list) or len(value) > MAX_ROWS:
        raise HubError("invalid_rows_or_limit")
    headers: set[str] = set()
    rows: list[dict[str, object]] = []
    for row in value:
        if not isinstance(row, dict):
            raise HubError("invalid_row_shape")
        for key in row:
            if not isinstance(key, str) or len(key) > 128:
                raise HubError("invalid_column")
            headers.add(key)
        if len(headers) > MAX_COLS:
            raise HubError("column_limit")
        rows.append(row)
    return Tabular(tuple(sorted(headers)), tuple(rows))


def _number(value: object) -> int:
    if isinstance(value, str) and re.fullmatch(r"-?\d{1,13}", value):
        value = int(value)
    if type(value) is not int or abs(value) > MAX_NUMBER:
        raise ValueError("Invalid integer")
    return value


def normalize(data: Tabular, spec: SourceSpec, week: str, quality: Quality) -> list[Record]:
    fields = COMMON + METRICS[spec.domain]
    quality.rows, quality.columns = len(data.rows), len(data.headers)
    quality.field_types = {
        "record_id": "identifier",
        "date": "iso_week_or_date",
        "currency": "SAR",
        **{field: "integer" for field in METRICS[spec.domain]},
    }
    if not data.rows:
        quality.note("empty_source")
    for field in fields:
        explicit = spec.columns.get(field, field)
        if explicit in data.headers:
            quality.mapping[field] = explicit
            continue
        candidates = [
            name
            for name in data.headers
            if name.isascii()
            and name.lower().replace(" ", "_").replace("-", "_") in (field, *ALIASES[field])
        ]
        if len(candidates) == 1:
            quality.suggestions[field] = candidates[0]
        quality.note("unmapped_column", field)
    if len(set(quality.mapping.values())) != len(quality.mapping):
        quality.note("ambiguous_mapping")
    if len(quality.mapping) != len(fields) or quality.issue_count:
        return []
    normalized: list[Record] = []
    for row_no, raw in enumerate(data.rows, start=1):
        before = quality.issue_count
        values = {field: raw.get(quality.mapping[field]) for field in fields}
        rec = values["record_id"]
        rec_id = rec if isinstance(rec, str) and _ID.fullmatch(rec) else None
        for field, value in values.items():
            if value is None or (isinstance(value, str) and not value.strip()):
                quality.note("missing_value", field, row_no)
        if before != quality.issue_count:
            if rec_id is not None:
                normalized.append(Record(rec_id, row_no, None))
            continue
        if rec_id is None:
            quality.note("invalid_record_id", "record_id", row_no)
        try:
            if iso_week(values["date"]) != week:
                quality.note("outside_report_week", "date", row_no)
        except ValueError:
            quality.note("invalid_date", "date", row_no)
        if values["currency"] != "SAR":
            quality.note("invalid_currency", "currency", row_no)
        metrics = {}
        for field in METRICS[spec.domain]:
            try:
                metric = _number(values[field])
                if field in {"orders", "conversions"} and metric < 0:
                    raise ValueError
                metrics[field] = metric
            except ValueError:
                quality.note("invalid_integer", field, row_no)
        if rec_id is not None:
            normalized.append(
                Record(rec_id, row_no, metrics if before == quality.issue_count else None)
            )
    return normalized


@dataclass(frozen=True)
class HubSnapshot:
    id: str
    reports: dict[str, Quality]
    row: WeeklyRow | None
    records: dict[str, dict[str, tuple[int, ...]]]
    missing_domains: tuple[Domain, ...]
