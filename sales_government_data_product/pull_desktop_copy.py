"""Pull nine Snowflake tables into DuckDB or MotherDuck.

Set DUCKDB_PATH in sales_government_data_product/.env, or in the environment:

- A file path, for example eseotres_dp.duckdb. The file is created when it
  does not exist.
- md:eseotres_dp, which also requires MOTHERDUCK_TOKEN in that same .env
  or in the environment.

Snowflake login comes from ~/.dbt/profiles.yml, profile eseotres_project,
target dev. The script prints table names and row counts only.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

import duckdb
import snowflake.connector
import yaml
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from dotenv import dotenv_values

SNOWFLAKE_DATABASE = "ESEOTRES_PHARMA"
CATALOG = "eseotres_dp"
MOTHERDUCK_PATH = "md:eseotres_dp"
PROFILE_NAME = "eseotres_project"
PROFILE_TARGET = "dev"
PROFILE_FIELDS = ("account", "user", "role", "warehouse", "private_key_path")

TABLES: tuple[tuple[str, str], ...] = (
    ("RAW_IMSS_BIENESTAR", "STG_CAMUNDA"),
    ("RAW_IMSS_BIENESTAR", "STG_IMSSB_INVOICES"),
    ("RAW_IMSS_BIENESTAR", "STG_XMLS"),
    ("RAW_IMSS_BIENESTAR", "STG_IMSB_PAYMENTS"),
    ("RAW_IMSS_BIENESTAR", "STG_IMSSB_PENALTIES"),
    ("RAW_IMSS_BIENESTAR", "STG_SAGI"),
    ("WRK_IMSS_BIENESTAR", "SAGI_SNAPSHOT"),
    ("WRK_IMSS_BIENESTAR", "WRK_IMSSB_INTEGRATION"),
    ("WRK_IMSS_BIENESTAR", "WRK_IMSSB_TRACKING"),
)

SCRIPT_DIR = Path(__file__).resolve().parent
BatchReader = Callable[[str, str], list]


class PullError(Exception):
    """A pull failure whose message names the table when one is known."""


@dataclass(frozen=True)
class Sink:
    kind: str
    path: str


@dataclass(frozen=True)
class SnowflakeTarget:
    account: str
    user: str
    role: str
    warehouse: str
    private_key_path: str
    private_key_passphrase: str | None = None


def environment(
    env: Mapping[str, str] | None = None,
    env_file: Path | None = None,
) -> dict[str, str]:
    if env is not None:
        return {key: value for key, value in env.items()}
    path = SCRIPT_DIR / ".env" if env_file is None else env_file
    merged: dict[str, str] = {}
    if path.exists():
        for key, value in dotenv_values(path).items():
            if value is not None:
                merged[key] = value
    merged.update(os.environ)
    return merged


def resolve_sink(env: Mapping[str, str]) -> Sink:
    raw = env.get("DUCKDB_PATH", "").strip()
    if not raw:
        raise PullError("DUCKDB_PATH is not set")
    if raw == MOTHERDUCK_PATH:
        token = env.get("MOTHERDUCK_TOKEN", "").strip()
        if not token:
            raise PullError("MOTHERDUCK_TOKEN is not set")
        return Sink(kind="motherduck", path=raw)
    if raw.startswith("md:"):
        raise PullError("DUCKDB_PATH must be a file path or md:eseotres_dp")
    return Sink(kind="file", path=raw)


def load_snowflake_target(profiles_path: Path) -> SnowflakeTarget:
    missing = f"dbt profile {PROFILE_NAME} target {PROFILE_TARGET} is missing"
    if not profiles_path.exists():
        raise PullError(missing)
    data = yaml.safe_load(profiles_path.read_text()) or {}
    profile = data.get(PROFILE_NAME)
    if not isinstance(profile, dict):
        raise PullError(missing)
    target = (profile.get("outputs") or {}).get(PROFILE_TARGET)
    if not isinstance(target, dict):
        raise PullError(missing)
    absent = [field for field in PROFILE_FIELDS if not target.get(field)]
    if absent:
        raise PullError(missing + ": " + ", ".join(absent))
    passphrase = target.get("private_key_passphrase")
    return SnowflakeTarget(
        account=str(target["account"]),
        user=str(target["user"]),
        role=str(target["role"]),
        warehouse=str(target["warehouse"]),
        private_key_path=str(target["private_key_path"]),
        private_key_passphrase=str(passphrase) if passphrase else None,
    )


def sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def publish_motherduck_token(env: Mapping[str, str], sink: Sink) -> None:
    """MotherDuck reads MOTHERDUCK_TOKEN from the process environment."""
    if sink.kind != "motherduck":
        return
    token = env.get("MOTHERDUCK_TOKEN", "").strip()
    if token:
        os.environ["MOTHERDUCK_TOKEN"] = token


def attach_sink(con: duckdb.DuckDBPyConnection, sink: Sink) -> None:
    if sink.kind == "motherduck":
        con.execute("INSTALL motherduck")
        con.execute("LOAD motherduck")
    con.execute(f"ATTACH {sql_literal(sink.path)} AS {CATALOG}")


def qualified_name(schema: str, table: str) -> str:
    return f"{SNOWFLAKE_DATABASE}.{schema}.{table}"


def replace_one(con: duckdb.DuckDBPyConnection, schema: str, table: str, batches: list) -> int:
    dest_schema = schema.lower()
    dest_table = table.lower()
    dest = f"{CATALOG}.{dest_schema}.{dest_table}"
    con.execute("BEGIN TRANSACTION")
    try:
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {CATALOG}.{dest_schema}")
        created = False
        row_count = 0
        for batch in batches:
            con.register("arrow_batch", batch)
            if not created:
                con.execute(f"CREATE OR REPLACE TABLE {dest} AS SELECT * FROM arrow_batch")
                created = True
            else:
                con.execute(f"INSERT INTO {dest} SELECT * FROM arrow_batch")
            row_count += batch.num_rows
            con.unregister("arrow_batch")
        if not created:
            raise PullError(f"failed to copy {qualified_name(schema, table)} (no Arrow schema)")
        con.execute("COMMIT")
        return row_count
    except Exception:
        try:
            con.execute("ROLLBACK")
        except duckdb.Error:
            pass
        raise


def copy_tables(con: duckdb.DuckDBPyConnection, read_batches: BatchReader) -> None:
    for schema, table in TABLES:
        name = qualified_name(schema, table)
        try:
            batches = read_batches(schema, table)
            row_count = replace_one(con, schema, table, batches)
        except PullError:
            raise
        except Exception as exc:
            raise PullError(f"failed to copy {name} ({type(exc).__name__})") from exc
        print(
            f"{name} -> {CATALOG}.{schema.lower()}.{table.lower()} rows={row_count}",
            flush=True,
        )


def _private_key_der(target: SnowflakeTarget) -> bytes:
    passphrase = (
        target.private_key_passphrase.encode() if target.private_key_passphrase else None
    )
    with open(target.private_key_path, "rb") as handle:
        key = serialization.load_pem_private_key(
            handle.read(),
            password=passphrase,
            backend=default_backend(),
        )
    return key.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


def connect_snowflake(target: SnowflakeTarget):
    return snowflake.connector.connect(
        account=target.account,
        user=target.user,
        role=target.role,
        warehouse=target.warehouse,
        private_key=_private_key_der(target),
        database=SNOWFLAKE_DATABASE,
    )


def read_table_batches(conn, schema: str, table: str) -> list:
    name = qualified_name(schema, table)
    try:
        cursor = conn.cursor()
        try:
            cursor.execute(f"SELECT * FROM {name}")
            batches = list(cursor.fetch_arrow_batches(force_microsecond_precision=True))
        finally:
            cursor.close()
        if batches:
            return batches
        cursor = conn.cursor()
        try:
            cursor.execute(f"SELECT * FROM {name} WHERE 1 = 0")
            empty = cursor.fetch_arrow_all(force_return_table=True)
        finally:
            cursor.close()
    except Exception as exc:
        raise PullError(f"failed to copy {name} ({type(exc).__name__})") from exc
    if empty is None:
        raise PullError(f"failed to copy {name} (no Arrow schema)")
    return [empty]


def snowflake_reader(target: SnowflakeTarget) -> tuple[object, BatchReader]:
    try:
        conn = connect_snowflake(target)
    except Exception as exc:
        raise PullError(f"failed to connect to Snowflake ({type(exc).__name__})") from exc
    return conn, lambda schema, table: read_table_batches(conn, schema, table)


def run(
    env: Mapping[str, str] | None = None,
    env_file: Path | None = None,
    profiles_path: Path | None = None,
    read_batches: BatchReader | None = None,
    attach: Callable[..., None] | None = None,
) -> int:
    try:
        loaded = environment(env, env_file)
        sink = resolve_sink(loaded)
        target = load_snowflake_target(
            Path.home() / ".dbt" / "profiles.yml" if profiles_path is None else profiles_path
        )
    except PullError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    publish_motherduck_token(loaded, sink)
    connection = duckdb.connect()
    snowflake_conn = None
    try:
        (attach_sink if attach is None else attach)(connection, sink)
        reader = read_batches
        if reader is None:
            snowflake_conn, reader = snowflake_reader(target)
        copy_tables(connection, reader)
    except PullError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        connection.close()
        if snowflake_conn is not None:
            snowflake_conn.close()
    return 0


def main() -> int:
    return run()


if __name__ == "__main__":
    sys.exit(main())
