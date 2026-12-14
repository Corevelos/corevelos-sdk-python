"""Managed PostgreSQL 17 surface (``/api/v1/databases``) — sync and async.

Covers provisioning, lifecycle (pause/resume/cold-archive/delete), credential
reveal & rotation, instant CoW & PITR branching, physical pgBackRest backups &
restore, curated extensions, Database Studio SQL/table/row operations, and live
PostgreSQL metrics & server logs.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence
from urllib.parse import quote

from ._client import AsyncCorevelosClient, CorevelosClient

_API = "/api/v1/databases"


def _db_path(database_id: str, suffix: str = "") -> str:
    return f"{_API}/{quote(database_id, safe='')}{suffix}"


def _build_create_body(
    name: str,
    *,
    project_id: Optional[str] = None,
    version: Optional[str] = None,
    database_name: Optional[str] = None,
    username: Optional[str] = None,
    cpu_milli: Optional[int] = None,
    memory_mib: Optional[int] = None,
    storage_mib: Optional[int] = None,
    auto_pause: Optional[bool] = None,
    idle_timeout_seconds: Optional[int] = None,
    cold_archive_after_pause_seconds: Optional[int] = None,
    public_access: Optional[bool] = None,
    pooling_enabled: Optional[bool] = None,
    ip_allowlist: Optional[Sequence[str]] = None,
    extensions: Optional[Sequence[str]] = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"name": name}
    if project_id is not None:
        body["projectId"] = project_id
    if version is not None:
        body["version"] = version
    if database_name is not None:
        body["databaseName"] = database_name
    if username is not None:
        body["username"] = username
    if cpu_milli is not None:
        body["cpuMilli"] = cpu_milli
    if memory_mib is not None:
        body["memoryMib"] = memory_mib
    if storage_mib is not None:
        body["storageMib"] = storage_mib
    if auto_pause is not None:
        body["autoPause"] = auto_pause
    if idle_timeout_seconds is not None:
        body["idleTimeoutSeconds"] = idle_timeout_seconds
    if cold_archive_after_pause_seconds is not None:
        body["coldArchiveAfterPauseSeconds"] = cold_archive_after_pause_seconds
    if public_access is not None:
        body["publicAccess"] = public_access
    if pooling_enabled is not None:
        body["poolingEnabled"] = pooling_enabled
    if ip_allowlist is not None:
        body["ipAllowlist"] = list(ip_allowlist)
    if extensions is not None:
        body["extensions"] = list(extensions)
    return body


def _build_update_body(
    *,
    auto_pause: Optional[bool] = None,
    idle_timeout_seconds: Optional[int] = None,
    cold_archive_after_pause_seconds: Optional[int] = None,
    public_access: Optional[bool] = None,
    pooling_enabled: Optional[bool] = None,
    ip_allowlist: Optional[Sequence[str]] = None,
    cpu_milli: Optional[int] = None,
    memory_mib: Optional[int] = None,
    storage_mib: Optional[int] = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if auto_pause is not None:
        body["autoPause"] = auto_pause
    if idle_timeout_seconds is not None:
        body["idleTimeoutSeconds"] = idle_timeout_seconds
    if cold_archive_after_pause_seconds is not None:
        body["coldArchiveAfterPauseSeconds"] = cold_archive_after_pause_seconds
    if public_access is not None:
        body["publicAccess"] = public_access
    if pooling_enabled is not None:
        body["poolingEnabled"] = pooling_enabled
    if ip_allowlist is not None:
        body["ipAllowlist"] = list(ip_allowlist)
    if cpu_milli is not None:
        body["cpuMilli"] = cpu_milli
    if memory_mib is not None:
        body["memoryMib"] = memory_mib
    if storage_mib is not None:
        body["storageMib"] = storage_mib
    if not body:
        raise ValueError("Provide at least one field to update")
    return body


def _build_branch_body(
    name: str,
    *,
    branch_name: Optional[str] = None,
    point_in_time: Optional[str] = None,
    auto_pause: Optional[bool] = None,
    idle_timeout_seconds: Optional[int] = None,
    cold_archive_after_pause_seconds: Optional[int] = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"name": name}
    if branch_name is not None:
        body["branchName"] = branch_name
    if point_in_time is not None:
        body["pointInTime"] = point_in_time
    if auto_pause is not None:
        body["autoPause"] = auto_pause
    if idle_timeout_seconds is not None:
        body["idleTimeoutSeconds"] = idle_timeout_seconds
    if cold_archive_after_pause_seconds is not None:
        body["coldArchiveAfterPauseSeconds"] = cold_archive_after_pause_seconds
    return body


def _build_restore_body(
    target_name: str,
    *,
    backup_id: Optional[str] = None,
    point_in_time: Optional[str] = None,
) -> dict[str, Any]:
    if not backup_id and not point_in_time:
        raise ValueError("Provide either backup_id or point_in_time to restore")
    body: dict[str, Any] = {"targetName": target_name}
    if backup_id is not None:
        body["backupId"] = backup_id
    if point_in_time is not None:
        body["pointInTime"] = point_in_time
    return body


class Databases:
    """Synchronous Managed PostgreSQL 17 client."""

    def __init__(self, client: CorevelosClient) -> None:
        self._client = client

    def list(
        self,
        *,
        project_id: Optional[str] = None,
        parent_database_id: Optional[str] = None,
        state: Optional[str] = None,
    ) -> dict[str, Any]:
        query: dict[str, Any] = {}
        if project_id is not None:
            query["projectId"] = project_id
        if parent_database_id is not None:
            query["parentDatabaseId"] = parent_database_id
        if state is not None:
            query["state"] = state
        return self._client.request(_API, required=("databases",), query=query)  # type: ignore[return-value]

    def create(
        self,
        name: str,
        *,
        project_id: Optional[str] = None,
        version: Optional[str] = None,
        database_name: Optional[str] = None,
        username: Optional[str] = None,
        cpu_milli: Optional[int] = None,
        memory_mib: Optional[int] = None,
        storage_mib: Optional[int] = None,
        auto_pause: Optional[bool] = None,
        idle_timeout_seconds: Optional[int] = None,
        cold_archive_after_pause_seconds: Optional[int] = None,
        public_access: Optional[bool] = None,
        pooling_enabled: Optional[bool] = None,
        ip_allowlist: Optional[Sequence[str]] = None,
        extensions: Optional[Sequence[str]] = None,
    ) -> dict[str, Any]:
        body = _build_create_body(
            name,
            project_id=project_id,
            version=version,
            database_name=database_name,
            username=username,
            cpu_milli=cpu_milli,
            memory_mib=memory_mib,
            storage_mib=storage_mib,
            auto_pause=auto_pause,
            idle_timeout_seconds=idle_timeout_seconds,
            cold_archive_after_pause_seconds=cold_archive_after_pause_seconds,
            public_access=public_access,
            pooling_enabled=pooling_enabled,
            ip_allowlist=ip_allowlist,
            extensions=extensions,
        )
        return self._client.request(
            _API, required=("id", "state", "connection"), method="POST", body=body
        )  # type: ignore[return-value]

    def get(self, database_id: str) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id), required=("id", "state", "connection")
        )  # type: ignore[return-value]

    def update(
        self,
        database_id: str,
        *,
        auto_pause: Optional[bool] = None,
        idle_timeout_seconds: Optional[int] = None,
        cold_archive_after_pause_seconds: Optional[int] = None,
        public_access: Optional[bool] = None,
        pooling_enabled: Optional[bool] = None,
        ip_allowlist: Optional[Sequence[str]] = None,
        cpu_milli: Optional[int] = None,
        memory_mib: Optional[int] = None,
        storage_mib: Optional[int] = None,
    ) -> dict[str, Any]:
        body = _build_update_body(
            auto_pause=auto_pause,
            idle_timeout_seconds=idle_timeout_seconds,
            cold_archive_after_pause_seconds=cold_archive_after_pause_seconds,
            public_access=public_access,
            pooling_enabled=pooling_enabled,
            ip_allowlist=ip_allowlist,
            cpu_milli=cpu_milli,
            memory_mib=memory_mib,
            storage_mib=storage_mib,
        )
        return self._client.request(
            _db_path(database_id), required=("id", "state"), method="PATCH", body=body
        )  # type: ignore[return-value]

    def delete(self, database_id: str) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id), required=("deleted", "databaseId"), method="DELETE"
        )  # type: ignore[return-value]

    def reveal_connection(self, database_id: str) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id, "/connection-string"),
            required=("host", "poolerHost", "port", "database", "username"),
            method="POST",
        )  # type: ignore[return-value]

    def rotate_password(self, database_id: str) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id, "/rotate-password"),
            required=("host", "poolerHost", "port", "database", "username"),
            method="POST",
        )  # type: ignore[return-value]

    def pause(self, database_id: str) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id, "/pause"), required=("id", "state"), method="POST"
        )  # type: ignore[return-value]

    def resume(self, database_id: str) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id, "/resume"), required=("id", "state"), method="POST"
        )  # type: ignore[return-value]

    def archive(self, database_id: str) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id, "/archive"), required=("id", "state"), method="POST"
        )  # type: ignore[return-value]

    def branch(
        self,
        database_id: str,
        name: str,
        *,
        branch_name: Optional[str] = None,
        point_in_time: Optional[str] = None,
        auto_pause: Optional[bool] = None,
        idle_timeout_seconds: Optional[int] = None,
        cold_archive_after_pause_seconds: Optional[int] = None,
    ) -> dict[str, Any]:
        body = _build_branch_body(
            name,
            branch_name=branch_name,
            point_in_time=point_in_time,
            auto_pause=auto_pause,
            idle_timeout_seconds=idle_timeout_seconds,
            cold_archive_after_pause_seconds=cold_archive_after_pause_seconds,
        )
        return self._client.request(
            _db_path(database_id, "/branches"),
            required=("id", "state", "connection"),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    def list_backups(self, database_id: str) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id, "/backups"), required=("backups", "pitrEnabled")
        )  # type: ignore[return-value]

    def create_backup(
        self,
        database_id: str,
        *,
        backup_type: str = "incr",
        label: Optional[str] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"type": backup_type}
        if label is not None:
            body["label"] = label
        return self._client.request(
            _db_path(database_id, "/backups"),
            required=("id", "databaseId", "type", "status"),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    def restore(
        self,
        database_id: str,
        target_name: str,
        *,
        backup_id: Optional[str] = None,
        point_in_time: Optional[str] = None,
    ) -> dict[str, Any]:
        body = _build_restore_body(target_name, backup_id=backup_id, point_in_time=point_in_time)
        return self._client.request(
            _db_path(database_id, "/restore"),
            required=("id", "state", "connection"),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    def list_extensions(self, database_id: str) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id, "/extensions"), required=("extensions",)
        )  # type: ignore[return-value]

    def enable_extension(
        self, database_id: str, name: str, *, schema: Optional[str] = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"name": name}
        if schema is not None:
            body["schema"] = schema
        return self._client.request(
            _db_path(database_id, "/extensions"),
            required=("extensions",),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    def disable_extension(self, database_id: str, extension_name: str) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id, f"/extensions/{quote(extension_name, safe='')}"),
            required=("extensions",),
            method="DELETE",
        )  # type: ignore[return-value]

    def list_tables(self, database_id: str, *, schema: Optional[str] = None) -> dict[str, Any]:
        query = {} if schema is None else {"schema": schema}
        return self._client.request(
            _db_path(database_id, "/studio/tables"), required=("schemas", "tables"), query=query
        )  # type: ignore[return-value]

    def get_table(
        self, database_id: str, table_name: str, *, schema: Optional[str] = None
    ) -> dict[str, Any]:
        query = {} if schema is None else {"schema": schema}
        return self._client.request(
            _db_path(database_id, f"/studio/tables/{quote(table_name, safe='')}"),
            required=("schema", "name", "columns", "indexes"),
            query=query,
        )  # type: ignore[return-value]

    def list_table_rows(
        self,
        database_id: str,
        table_name: str,
        *,
        schema: str = "public",
        limit: int = 50,
        offset: int = 0,
        order_by: Optional[str] = None,
        order_dir: str = "asc",
    ) -> dict[str, Any]:
        query: dict[str, Any] = {
            "schema": schema,
            "limit": limit,
            "offset": offset,
            "orderDir": order_dir,
        }
        if order_by is not None:
            query["orderBy"] = order_by
        return self._client.request(
            _db_path(database_id, f"/studio/tables/{quote(table_name, safe='')}/rows"),
            required=("schema", "table", "columns", "rows", "totalRows"),
            query=query,
        )  # type: ignore[return-value]

    def insert_table_row(
        self,
        database_id: str,
        table_name: str,
        values: Mapping[str, Any],
        *,
        schema: str = "public",
    ) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id, f"/studio/tables/{quote(table_name, safe='')}/rows"),
            required=("affectedRows",),
            method="POST",
            body={"schema": schema, "values": dict(values)},
        )  # type: ignore[return-value]

    def update_table_row(
        self,
        database_id: str,
        table_name: str,
        *,
        primary_key: Mapping[str, Any],
        values: Mapping[str, Any],
        schema: str = "public",
    ) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id, f"/studio/tables/{quote(table_name, safe='')}/rows"),
            required=("affectedRows",),
            method="PATCH",
            body={"schema": schema, "primaryKey": dict(primary_key), "values": dict(values)},
        )  # type: ignore[return-value]

    def delete_table_row(
        self,
        database_id: str,
        table_name: str,
        *,
        primary_key: Mapping[str, Any],
        schema: str = "public",
    ) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id, f"/studio/tables/{quote(table_name, safe='')}/rows"),
            required=("affectedRows",),
            method="DELETE",
            body={"schema": schema, "primaryKey": dict(primary_key)},
        )  # type: ignore[return-value]

    def run_query(
        self,
        database_id: str,
        sql: str,
        *,
        read_only: bool = False,
        max_rows: int = 250,
        timeout_ms: int = 10_000,
    ) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id, "/studio/query"),
            required=("command", "columns", "rows", "rowCount", "truncated", "durationMs"),
            method="POST",
            body={"sql": sql, "readOnly": read_only, "maxRows": max_rows, "timeoutMs": timeout_ms},
        )  # type: ignore[return-value]

    def get_metrics(self, database_id: str) -> dict[str, Any]:
        return self._client.request(
            _db_path(database_id, "/metrics"),
            required=("databaseId", "state", "activeConnections", "maxConnections"),
        )  # type: ignore[return-value]

    def get_logs(self, database_id: str, *, tail: Optional[int] = None) -> dict[str, Any]:
        query = {} if tail is None else {"tail": tail}
        return self._client.request(
            _db_path(database_id, "/logs"), required=("databaseId", "lines"), query=query
        )  # type: ignore[return-value]


class AsyncDatabases:
    """Asynchronous Managed PostgreSQL 17 client."""

    def __init__(self, client: AsyncCorevelosClient) -> None:
        self._client = client

    async def list(
        self,
        *,
        project_id: Optional[str] = None,
        parent_database_id: Optional[str] = None,
        state: Optional[str] = None,
    ) -> dict[str, Any]:
        query: dict[str, Any] = {}
        if project_id is not None:
            query["projectId"] = project_id
        if parent_database_id is not None:
            query["parentDatabaseId"] = parent_database_id
        if state is not None:
            query["state"] = state
        return await self._client.request(_API, required=("databases",), query=query)  # type: ignore[return-value]

    async def create(
        self,
        name: str,
        *,
        project_id: Optional[str] = None,
        version: Optional[str] = None,
        database_name: Optional[str] = None,
        username: Optional[str] = None,
        cpu_milli: Optional[int] = None,
        memory_mib: Optional[int] = None,
        storage_mib: Optional[int] = None,
        auto_pause: Optional[bool] = None,
        idle_timeout_seconds: Optional[int] = None,
        cold_archive_after_pause_seconds: Optional[int] = None,
        public_access: Optional[bool] = None,
        pooling_enabled: Optional[bool] = None,
        ip_allowlist: Optional[Sequence[str]] = None,
        extensions: Optional[Sequence[str]] = None,
    ) -> dict[str, Any]:
        body = _build_create_body(
            name,
            project_id=project_id,
            version=version,
            database_name=database_name,
            username=username,
            cpu_milli=cpu_milli,
            memory_mib=memory_mib,
            storage_mib=storage_mib,
            auto_pause=auto_pause,
            idle_timeout_seconds=idle_timeout_seconds,
            cold_archive_after_pause_seconds=cold_archive_after_pause_seconds,
            public_access=public_access,
            pooling_enabled=pooling_enabled,
            ip_allowlist=ip_allowlist,
            extensions=extensions,
        )
        return await self._client.request(
            _API, required=("id", "state", "connection"), method="POST", body=body
        )  # type: ignore[return-value]

    async def get(self, database_id: str) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id), required=("id", "state", "connection")
        )  # type: ignore[return-value]

    async def update(
        self,
        database_id: str,
        *,
        auto_pause: Optional[bool] = None,
        idle_timeout_seconds: Optional[int] = None,
        cold_archive_after_pause_seconds: Optional[int] = None,
        public_access: Optional[bool] = None,
        pooling_enabled: Optional[bool] = None,
        ip_allowlist: Optional[Sequence[str]] = None,
        cpu_milli: Optional[int] = None,
        memory_mib: Optional[int] = None,
        storage_mib: Optional[int] = None,
    ) -> dict[str, Any]:
        body = _build_update_body(
            auto_pause=auto_pause,
            idle_timeout_seconds=idle_timeout_seconds,
            cold_archive_after_pause_seconds=cold_archive_after_pause_seconds,
            public_access=public_access,
            pooling_enabled=pooling_enabled,
            ip_allowlist=ip_allowlist,
            cpu_milli=cpu_milli,
            memory_mib=memory_mib,
            storage_mib=storage_mib,
        )
        return await self._client.request(
            _db_path(database_id), required=("id", "state"), method="PATCH", body=body
        )  # type: ignore[return-value]

    async def delete(self, database_id: str) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id), required=("deleted", "databaseId"), method="DELETE"
        )  # type: ignore[return-value]

    async def reveal_connection(self, database_id: str) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id, "/connection-string"),
            required=("host", "poolerHost", "port", "database", "username"),
            method="POST",
        )  # type: ignore[return-value]

    async def rotate_password(self, database_id: str) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id, "/rotate-password"),
            required=("host", "poolerHost", "port", "database", "username"),
            method="POST",
        )  # type: ignore[return-value]

    async def pause(self, database_id: str) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id, "/pause"), required=("id", "state"), method="POST"
        )  # type: ignore[return-value]

    async def resume(self, database_id: str) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id, "/resume"), required=("id", "state"), method="POST"
        )  # type: ignore[return-value]

    async def archive(self, database_id: str) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id, "/archive"), required=("id", "state"), method="POST"
        )  # type: ignore[return-value]

    async def branch(
        self,
        database_id: str,
        name: str,
        *,
        branch_name: Optional[str] = None,
        point_in_time: Optional[str] = None,
        auto_pause: Optional[bool] = None,
        idle_timeout_seconds: Optional[int] = None,
        cold_archive_after_pause_seconds: Optional[int] = None,
    ) -> dict[str, Any]:
        body = _build_branch_body(
            name,
            branch_name=branch_name,
            point_in_time=point_in_time,
            auto_pause=auto_pause,
            idle_timeout_seconds=idle_timeout_seconds,
            cold_archive_after_pause_seconds=cold_archive_after_pause_seconds,
        )
        return await self._client.request(
            _db_path(database_id, "/branches"),
            required=("id", "state", "connection"),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    async def list_backups(self, database_id: str) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id, "/backups"), required=("backups", "pitrEnabled")
        )  # type: ignore[return-value]

    async def create_backup(
        self,
        database_id: str,
        *,
        backup_type: str = "incr",
        label: Optional[str] = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"type": backup_type}
        if label is not None:
            body["label"] = label
        return await self._client.request(
            _db_path(database_id, "/backups"),
            required=("id", "databaseId", "type", "status"),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    async def restore(
        self,
        database_id: str,
        target_name: str,
        *,
        backup_id: Optional[str] = None,
        point_in_time: Optional[str] = None,
    ) -> dict[str, Any]:
        body = _build_restore_body(target_name, backup_id=backup_id, point_in_time=point_in_time)
        return await self._client.request(
            _db_path(database_id, "/restore"),
            required=("id", "state", "connection"),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    async def list_extensions(self, database_id: str) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id, "/extensions"), required=("extensions",)
        )  # type: ignore[return-value]

    async def enable_extension(
        self, database_id: str, name: str, *, schema: Optional[str] = None
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"name": name}
        if schema is not None:
            body["schema"] = schema
        return await self._client.request(
            _db_path(database_id, "/extensions"),
            required=("extensions",),
            method="POST",
            body=body,
        )  # type: ignore[return-value]

    async def disable_extension(self, database_id: str, extension_name: str) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id, f"/extensions/{quote(extension_name, safe='')}"),
            required=("extensions",),
            method="DELETE",
        )  # type: ignore[return-value]

    async def list_tables(self, database_id: str, *, schema: Optional[str] = None) -> dict[str, Any]:
        query = {} if schema is None else {"schema": schema}
        return await self._client.request(
            _db_path(database_id, "/studio/tables"), required=("schemas", "tables"), query=query
        )  # type: ignore[return-value]

    async def get_table(
        self, database_id: str, table_name: str, *, schema: Optional[str] = None
    ) -> dict[str, Any]:
        query = {} if schema is None else {"schema": schema}
        return await self._client.request(
            _db_path(database_id, f"/studio/tables/{quote(table_name, safe='')}"),
            required=("schema", "name", "columns", "indexes"),
            query=query,
        )  # type: ignore[return-value]

    async def list_table_rows(
        self,
        database_id: str,
        table_name: str,
        *,
        schema: str = "public",
        limit: int = 50,
        offset: int = 0,
        order_by: Optional[str] = None,
        order_dir: str = "asc",
    ) -> dict[str, Any]:
        query: dict[str, Any] = {
            "schema": schema,
            "limit": limit,
            "offset": offset,
            "orderDir": order_dir,
        }
        if order_by is not None:
            query["orderBy"] = order_by
        return await self._client.request(
            _db_path(database_id, f"/studio/tables/{quote(table_name, safe='')}/rows"),
            required=("schema", "table", "columns", "rows", "totalRows"),
            query=query,
        )  # type: ignore[return-value]

    async def insert_table_row(
        self,
        database_id: str,
        table_name: str,
        values: Mapping[str, Any],
        *,
        schema: str = "public",
    ) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id, f"/studio/tables/{quote(table_name, safe='')}/rows"),
            required=("affectedRows",),
            method="POST",
            body={"schema": schema, "values": dict(values)},
        )  # type: ignore[return-value]

    async def update_table_row(
        self,
        database_id: str,
        table_name: str,
        *,
        primary_key: Mapping[str, Any],
        values: Mapping[str, Any],
        schema: str = "public",
    ) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id, f"/studio/tables/{quote(table_name, safe='')}/rows"),
            required=("affectedRows",),
            method="PATCH",
            body={"schema": schema, "primaryKey": dict(primary_key), "values": dict(values)},
        )  # type: ignore[return-value]

    async def delete_table_row(
        self,
        database_id: str,
        table_name: str,
        *,
        primary_key: Mapping[str, Any],
        schema: str = "public",
    ) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id, f"/studio/tables/{quote(table_name, safe='')}/rows"),
            required=("affectedRows",),
            method="DELETE",
            body={"schema": schema, "primaryKey": dict(primary_key)},
        )  # type: ignore[return-value]

    async def run_query(
        self,
        database_id: str,
        sql: str,
        *,
        read_only: bool = False,
        max_rows: int = 250,
        timeout_ms: int = 10_000,
    ) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id, "/studio/query"),
            required=("command", "columns", "rows", "rowCount", "truncated", "durationMs"),
            method="POST",
            body={"sql": sql, "readOnly": read_only, "maxRows": max_rows, "timeoutMs": timeout_ms},
        )  # type: ignore[return-value]

    async def get_metrics(self, database_id: str) -> dict[str, Any]:
        return await self._client.request(
            _db_path(database_id, "/metrics"),
            required=("databaseId", "state", "activeConnections", "maxConnections"),
        )  # type: ignore[return-value]

    async def get_logs(self, database_id: str, *, tail: Optional[int] = None) -> dict[str, Any]:
        query = {} if tail is None else {"tail": tail}
        return await self._client.request(
            _db_path(database_id, "/logs"), required=("databaseId", "lines"), query=query
        )  # type: ignore[return-value]
