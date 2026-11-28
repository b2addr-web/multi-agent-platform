"""Read-only connectors. Format and transport policy stays outside the workflow."""

import asyncio
import csv
import json
import os
import re
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import closing
from dataclasses import dataclass
from importlib import import_module
from io import BytesIO, StringIO
from ipaddress import IPv6Address, ip_address
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile

from .data_schema import (
    COMMON,
    MAX_COLS,
    MAX_FILE,
    MAX_NETWORK,
    MAX_ROWS,
    METRICS,
    HubError,
    SourceSpec,
    Tabular,
    tabular,
)
from .mcp_sources import read_local_source


@dataclass(frozen=True)
class Context:
    root: Path
    origins: frozenset[str]
    timeout: float


Connector = Callable[[Context, SourceSpec], Awaitable[Tabular]]
EXCEL_STARTUP_SECONDS = 10.0


def _prepare_excel() -> None:
    try:
        import_module("openpyxl")
        import_module("defusedxml.ElementTree")
    except ImportError:
        raise HubError("install_excel_extra") from None


def _file(ctx: Context, spec: SourceSpec, *suffixes: str) -> bytes:
    if not spec.path:
        raise HubError("missing_source_path")
    return read_local_source(ctx.root, spec.path, suffixes, MAX_FILE)


def _table(headers: tuple[object, ...], rows: list[tuple[object, ...]]) -> Tabular:
    if (
        not headers
        or len(headers) > MAX_COLS
        or len(rows) > MAX_ROWS
        or not all(isinstance(header, str) and 0 < len(header) <= 128 for header in headers)
        or len(set(headers)) != len(headers)
    ):
        raise HubError("invalid_header_or_limit")
    keys = tuple(str(header) for header in headers)
    if any(len(row) != len(keys) for row in rows):
        raise HubError("invalid_row_width")
    return Tabular(keys, tuple(dict(zip(keys, row, strict=True)) for row in rows))


def _unique_object(items: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(items)
    if len(result) != len(items):
        raise HubError("duplicate_json_key")
    return result


def json_rows(data: bytes) -> Tabular:
    value = json.loads(data, object_pairs_hook=_unique_object)
    if isinstance(value, dict) and set(value) == {"rows"}:
        value = value["rows"]
    return tabular(value)


async def json_source(ctx: Context, spec: SourceSpec) -> Tabular:
    return await asyncio.to_thread(lambda: json_rows(_file(ctx, spec, ".json")))


def _csv_source(ctx: Context, spec: SourceSpec) -> Tabular:
    reader = csv.reader(
        StringIO(_file(ctx, spec, ".csv").decode("utf-8-sig"), newline=""), strict=True
    )
    headers = tuple(next(reader, ()))
    rows: list[tuple[object, ...]] = []
    for row in reader:
        if len(rows) >= MAX_ROWS or len(row) > MAX_COLS:
            raise HubError("row_or_column_limit")
        rows.append(tuple(row))
    return _table(headers, rows)


async def csv_source(ctx: Context, spec: SourceSpec) -> Tabular:
    return await asyncio.to_thread(_csv_source, ctx, spec)


def _xlsx(data: bytes, sheet: str | None) -> Tabular:
    try:
        from defusedxml.ElementTree import fromstring  # type: ignore[import-untyped]
        from openpyxl import load_workbook  # type: ignore[import-untyped]
        from openpyxl.utils.cell import column_index_from_string  # type: ignore[import-untyped]
    except ImportError:
        raise HubError("install_excel_extra") from None
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if (
            len(entries) > 128
            or sum(part.file_size for part in entries) > 16 * 1024**2
            or len({part.filename.lower() for part in entries}) != len(entries)
        ):
            raise HubError("xlsx_archive_limit")
        for part in entries:
            name = part.filename.lower()
            if (
                part.file_size > MAX_FILE
                or part.file_size > max(1024, part.compress_size * 100)
                or part.flag_bits & 1
            ):
                raise HubError("xlsx_archive_limit")
            if (
                "vbaproject" in name
                or "/externallinks/" in name
                or "/macrosheets/" in name
                or "/embeddings/" in name
                or "/activex/" in name
                or name.startswith("/")
                or "\\" in name
                or ".." in name.split("/")
            ):
                raise HubError("xlsx_active_or_external_content")
            if name.endswith((".xml", ".rels")):
                xml = archive.read(part)
                if b"macroenabled" in xml.lower() and name == "[content_types].xml":
                    raise HubError("xlsx_active_or_external_content")
                document = fromstring(
                    xml, forbid_dtd=True, forbid_entities=True, forbid_external=True
                )
                for element in document.iter():
                    tag = element.tag.rsplit("}", 1)[-1]
                    if element.get("TargetMode", "").casefold() == "external" or (
                        tag in {"f", "ddeLink", "oleLink"} and "/worksheets/" in name
                    ):
                        raise HubError("xlsx_active_or_external_content")
                    if "/worksheets/" in name and tag in {"row", "c"}:
                        ref = element.get("r", "")
                        coord = re.fullmatch(r"([A-Z]{1,3})([0-9]{1,7})", ref)
                        row = int(coord[2]) if coord else int(ref) if ref.isdecimal() else 0
                        if not 1 <= row <= MAX_ROWS + 1 or (
                            coord and column_index_from_string(coord[1]) > MAX_COLS
                        ):
                            raise HubError("xlsx_dimensions")
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
    try:
        if sheet is None or sheet not in workbook.sheetnames:
            raise HubError("xlsx_sheet_not_configured")
        selected = workbook[sheet]
        # Do not trust spreadsheet dimension metadata.
        selected.reset_dimensions()
        values = selected.iter_rows(values_only=True, max_col=MAX_COLS)
        header = list(next(values, ()))
        while header and header[-1] is None:
            header.pop()
        rows: list[tuple[object, ...]] = []
        for row_values in values:
            if any(value is not None for value in row_values[len(header) :]):
                raise HubError("invalid_row_width")
            rows.append(tuple(row_values[: len(header)]))
        return _table(tuple(header), rows)
    finally:
        workbook.close()


async def excel_source(ctx: Context, spec: SourceSpec) -> Tabular:
    try:
        # Cold dependency initialization has a separate cap. It never reads the source.
        async with asyncio.timeout(EXCEL_STARTUP_SECONDS):
            await asyncio.to_thread(_prepare_excel)
    except TimeoutError:
        raise HubError("excel_startup_timeout") from None
    async with asyncio.timeout(ctx.timeout):
        return await asyncio.to_thread(lambda: _xlsx(_file(ctx, spec, ".xlsx"), spec.sheet))


def _identifier(value: str | None) -> str:
    if not value or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", value):
        raise HubError("invalid_sql_identifier")
    return f'"{value}"'


def _sql_columns(spec: SourceSpec) -> tuple[str, ...]:
    names = tuple(spec.columns.get(key, key) for key in COMMON + METRICS[spec.domain])
    for name in names:
        _identifier(name)
    return names


def _sqlite_source(ctx: Context, spec: SourceSpec) -> Tabular:
    table = _identifier(spec.table)
    headers = _sql_columns(spec)
    payload = _file(ctx, spec, ".sqlite", ".sqlite3", ".db")
    if not payload.startswith(b"SQLite format 3\0") or payload[18:20] != b"\x01\x01":
        raise HubError("sqlite_requires_rollback_journal_snapshot")
    if not hasattr(sqlite3.Connection, "deserialize"):
        raise HubError("sqlite_deserialize_unavailable")
    with closing(sqlite3.connect(":memory:")) as connection:
        connection.deserialize(payload)
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("PRAGMA query_only=ON")
        connection.set_progress_handler(_progress_limit(2000), 1000)
        tables = {
            row[1]
            for row in connection.execute("PRAGMA main.table_list")
            if row[2] == "table" and not str(row[1]).startswith("sqlite_")
        }
        if spec.table not in tables:
            raise HubError("sql_table_not_available")
        available = {
            row[1] for row in connection.execute(f"PRAGMA main.table_xinfo({table})") if row[6] == 0
        }
        if not set(headers) <= available:
            raise HubError("sql_columns_not_available")

        def authorize(
            action: int,
            arg: str | None,
            column: str | None,
            database: str | None,
            trigger: str | None,
        ) -> int:
            if action == sqlite3.SQLITE_SELECT or (
                action == sqlite3.SQLITE_READ
                and database == "main"
                and arg == spec.table
                and column in headers
                and trigger is None
            ):
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        connection.set_authorizer(authorize)
        selected = ", ".join(map(_identifier, headers))
        rows = connection.execute(f"SELECT {selected} FROM main.{table} LIMIT {MAX_ROWS + 1}")
        return _table(headers, list(rows))


async def sqlite_source(ctx: Context, spec: SourceSpec) -> Tabular:
    return await asyncio.to_thread(_sqlite_source, ctx, spec)


def _progress_limit(num_steps: int) -> Callable[[], int]:
    def progress() -> int:
        nonlocal num_steps
        num_steps -= 1
        return int(num_steps <= 0)

    return progress


def _credential(name: str | None) -> str:
    value = os.environ.get(name, "") if name else ""
    if not value:
        raise HubError("credential_missing")
    return value


async def postgres_source(ctx: Context, spec: SourceSpec) -> Tabular:
    try:
        import asyncpg  # type: ignore[import-untyped]
    except ImportError:
        raise HubError("install_postgres_extra") from None
    table = _identifier(spec.table)
    headers = _sql_columns(spec)
    host = spec.pg_host or "127.0.0.1"
    if host not in {"127.0.0.1", "::1"} or not spec.pg_database:
        raise HubError("postgres_requires_loopback_database")
    _identifier(spec.pg_database)
    connection = await asyncpg.connect(
        host=host,
        port=spec.pg_port,
        database=spec.pg_database,
        user=_credential(spec.pg_user_env),
        password=_credential(spec.pg_password_env),
        timeout=ctx.timeout,
        command_timeout=ctx.timeout,
        statement_cache_size=0,
        server_settings={"default_transaction_read_only": "on", "search_path": "pg_catalog"},
    )
    try:
        async with connection.transaction(readonly=True):
            if (
                await connection.fetchval(
                    "SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls "
                    "FROM pg_catalog.pg_roles WHERE rolname = current_user"
                )
                is not False
            ):
                raise HubError("postgres_requires_limited_role")
            can_read_safely = await connection.fetchval(
                "SELECT NOT (pg_catalog.has_table_privilege(current_user, c.oid, "
                "'INSERT, UPDATE, DELETE, TRUNCATE, TRIGGER') OR "
                "pg_catalog.has_any_column_privilege(current_user, c.oid, 'INSERT, UPDATE')) "
                "FROM pg_catalog.pg_class c "
                "JOIN pg_catalog.pg_namespace n ON c.relnamespace=n.oid "
                "WHERE n.nspname='public' AND c.relname=$1 AND c.relkind='r'",
                spec.table,
            )
            if can_read_safely is None:
                raise HubError("sql_table_not_available")
            if can_read_safely is not True:
                raise HubError("postgres_requires_limited_role")
            columns = ", ".join(
                f"CASE WHEN pg_catalog.octet_length({name}::text) <= 4096 THEN {name}::text END"
                for name in map(_identifier, headers)
            )
            rows = await connection.fetch(
                f'SELECT {columns} FROM "public".{table} LIMIT {MAX_ROWS + 1}'
            )
            return _table(headers, [tuple(row) for row in rows])
    finally:
        # No pooling or background task; terminate even if the overall deadline cancelled us.
        connection.terminate()


def _endpoint(ctx: Context, spec: SourceSpec) -> str:
    url = spec.url or ""
    if not url or "\\" in url or any(ch.isspace() or ord(ch) < 32 for ch in url):
        raise HubError("endpoint_denied")
    try:
        parts = urlsplit(url)
        address = ip_address(parts.hostname or "")
        port = parts.port
    except ValueError:
        raise HubError("endpoint_denied") from None
    origin = f"{parts.scheme}://{parts.netloc}"
    translated = isinstance(address, IPv6Address) and (
        address.ipv4_mapped is not None
        or address.sixtofour is not None
        or address.teredo is not None
        or address.exploded.startswith("0064:ff9b:")
    )
    if (
        translated
        or origin not in ctx.origins
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or "%" in parts.netloc
        or not parts.path.startswith("/")
        or port == 0
        or address.is_multicast
        or not (
            address.is_loopback
            and parts.scheme in {"http", "https"}
            or address.is_global
            and not address.is_reserved
            and parts.scheme == "https"
        )
    ):
        raise HubError("endpoint_denied")
    return url


def _auth(spec: SourceSpec) -> dict[str, str]:
    return {"Authorization": "Bearer " + _credential(spec.token_env)} if spec.token_env else {}


async def rest_source(ctx: Context, spec: SourceSpec) -> Tabular:
    try:
        import httpx
    except ImportError:
        raise HubError("install_data_http_extra") from None
    url = _endpoint(ctx, spec)
    headers = {**_auth(spec), "Accept": "application/json", "Accept-Encoding": "identity"}
    async with (
        httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=ctx.timeout) as client,
        client.stream("GET", url, headers=headers) as response,
    ):
        if (
            response.status_code != 200
            or response.headers.get("content-encoding", "identity") != "identity"
        ):
            raise HubError("rest_response_rejected")
        data = bytearray()
        async for chunk in response.aiter_raw(chunk_size=8192):
            data.extend(chunk)
            if len(data) > MAX_NETWORK:
                raise HubError("network_byte_limit")
        return json_rows(bytes(data))


async def mcp_source(ctx: Context, spec: SourceSpec) -> Tabular:
    try:
        import httpx2
        from mcp import Client
        from mcp.client.streamable_http import streamable_http_client
    except ImportError:
        raise HubError("install_mcp_extra") from None
    url = _endpoint(ctx, spec)
    if not spec.tool or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", spec.tool):
        raise HubError("mcp_tool_not_configured")

    class BoundedStream(httpx2.AsyncByteStream):
        def __init__(self, child: httpx2.AsyncByteStream) -> None:
            self.child = child

        async def __aiter__(self) -> AsyncIterator[bytes]:
            count = 0
            async for chunk in self.child:
                count += len(chunk)
                if count > MAX_NETWORK:
                    raise HubError("network_byte_limit")
                yield chunk

        async def aclose(self) -> None:
            await self.child.aclose()

    async def outbound(request: httpx2.Request) -> None:
        if request.url != httpx2.URL(url) or request.method not in {"GET", "POST"}:
            raise HubError("endpoint_denied")

    async def inbound(response: httpx2.Response) -> None:
        if (
            response.is_redirect
            or response.headers.get("content-encoding", "identity") != "identity"
        ):
            raise HubError("mcp_response_rejected")
        if not isinstance(response.stream, httpx2.AsyncByteStream):
            raise HubError("mcp_response_rejected")
        response.stream = BoundedStream(response.stream)

    async with httpx2.AsyncClient(
        trust_env=False,
        follow_redirects=False,
        timeout=ctx.timeout,
        headers={**_auth(spec), "Accept-Encoding": "identity"},
        event_hooks={"request": [outbound], "response": [inbound]},
    ) as http:
        transport = streamable_http_client(
            url,
            http_client=http,
            terminate_on_close=False,
            max_sse_event_size=MAX_NETWORK,
        )
        failure = None
        data: object = None
        async with Client(transport, read_timeout_seconds=ctx.timeout) as client:
            catalog = (await client.list_tools()).tools
            tool = next((item for item in catalog if item.name == spec.tool), None)
            if not tool or not tool.annotations or tool.annotations.read_only_hint is not True:
                failure = "mcp_requires_read_only_tool"
            else:
                result = await client.call_tool(spec.tool, {})
                if result.is_error:
                    failure = "mcp_invalid_structured_rows"
                data = result.structured_content
        if failure:
            raise HubError(failure)
        if not isinstance(data, dict) or set(data) != {"rows"}:
            raise HubError("mcp_invalid_structured_rows")
        return tabular(data["rows"])


class ConnectorRegistry:
    def __init__(self) -> None:
        self.connectors: dict[str, Connector] = {}

    def add(self, name: str, connector: Connector) -> None:
        if name in self.connectors:
            raise ValueError("Duplicate connector")
        self.connectors[name] = connector

    async def read(self, ctx: Context, spec: SourceSpec) -> Tabular:
        connector = self.connectors.get(spec.kind)
        if connector is None:
            raise HubError("unknown_connector")
        if connector is excel_source:
            return await excel_source(ctx, spec)
        async with asyncio.timeout(ctx.timeout):
            return await connector(ctx, spec)


def default_registry() -> ConnectorRegistry:
    registry = ConnectorRegistry()
    registry.add("excel", excel_source)
    registry.add("csv", csv_source)
    registry.add("json", json_source)
    registry.add("sqlite", sqlite_source)
    registry.add("postgres", postgres_source)
    registry.add("rest", rest_source)
    registry.add("mcp", mcp_source)
    return registry
