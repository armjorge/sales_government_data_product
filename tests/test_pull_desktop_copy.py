import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

import duckdb
import pyarrow as pa
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sales_government_data_product"))

import pull_desktop_copy as pull


def arrow(rows: dict) -> pa.Table:
    return pa.table(rows)


def profile_yaml(path: Path, *, include_target: bool = True, drop_field: str | None = None) -> None:
    target = {
        "type": "snowflake",
        "account": "acct",
        "user": "loader",
        "role": "DBT_ROLE",
        "warehouse": "COMPUTE_WH",
        "private_key_path": "/tmp/not-a-real-key.p8",
    }
    if drop_field:
        target.pop(drop_field)
    body = {"eseotres_project": {"target": "dev", "outputs": {}}}
    if include_target:
        body["eseotres_project"]["outputs"]["dev"] = target
    path.write_text(yaml.safe_dump(body))


def nine_tables() -> dict[tuple[str, str], pa.Table]:
    tables = {}
    for index, (schema, table) in enumerate(pull.TABLES):
        tables[(schema, table)] = arrow({"id": [index]})
    return tables


class SinkAndProfileTests(unittest.TestCase):
    def test_motherduck_without_token_fails_before_attach(self):
        attached = []

        def attach(con, sink):
            attached.append(sink)

        code = pull.run(
            env={"DUCKDB_PATH": "md:eseotres_dp", "MOTHERDUCK_TOKEN": "  "},
            profiles_path=Path("/tmp/does-not-matter.yml"),
            attach=attach,
            read_batches=lambda schema, table: [],
        )
        self.assertEqual(code, 1)
        self.assertEqual(attached, [])

    def test_motherduck_token_from_env_is_published_before_attach(self):
        seen = {}

        def attach(con, sink):
            seen["token"] = os.environ.get("MOTHERDUCK_TOKEN")
            seen["kind"] = sink.kind
            pull.attach_sink(
                con, pull.Sink(kind="file", path=str(Path(directory) / "sink.duckdb"))
            )

        with tempfile.TemporaryDirectory() as directory:
            profiles = Path(directory) / "profiles.yml"
            profile_yaml(profiles)
            previous = os.environ.get("MOTHERDUCK_TOKEN")
            try:
                code = pull.run(
                    env={
                        "DUCKDB_PATH": "md:eseotres_dp",
                        "MOTHERDUCK_TOKEN": "desk-token",
                    },
                    profiles_path=profiles,
                    attach=attach,
                    read_batches=lambda schema, table: [arrow({"id": [1]})],
                )
            finally:
                if previous is None:
                    os.environ.pop("MOTHERDUCK_TOKEN", None)
                else:
                    os.environ["MOTHERDUCK_TOKEN"] = previous
        self.assertEqual(code, 0)
        self.assertEqual(seen["kind"], "motherduck")
        self.assertEqual(seen["token"], "desk-token")

    def test_file_path_is_accepted(self):
        sink = pull.resolve_sink({"DUCKDB_PATH": "eseotres_dp.duckdb"})
        self.assertEqual(sink.kind, "file")
        self.assertEqual(sink.path, "eseotres_dp.duckdb")

        attached = []

        def attach(con, sink):
            attached.append(sink.path)

        with tempfile.TemporaryDirectory() as directory:
            profiles = Path(directory) / "profiles.yml"
            code = pull.run(
                env={"DUCKDB_PATH": "eseotres_dp.duckdb"},
                profiles_path=profiles,
                attach=attach,
                read_batches=lambda schema, table: [],
            )
        self.assertEqual(code, 1)
        self.assertEqual(attached, [])

    def test_missing_profile_target_fails_before_attach(self):
        attached = []

        def attach(con, sink):
            attached.append(True)

        with tempfile.TemporaryDirectory() as directory:
            profiles = Path(directory) / "profiles.yml"
            profile_yaml(profiles, include_target=False)
            with self.assertRaises(pull.PullError):
                pull.load_snowflake_target(profiles)
            code = pull.run(
                env={"DUCKDB_PATH": "eseotres_dp.duckdb"},
                profiles_path=profiles,
                attach=attach,
                read_batches=lambda schema, table: [],
            )
        self.assertEqual(code, 1)
        self.assertEqual(attached, [])

    def test_profile_target_returns_fields_without_printing_them(self):
        with tempfile.TemporaryDirectory() as directory:
            profiles = Path(directory) / "profiles.yml"
            profile_yaml(profiles)
            target = pull.load_snowflake_target(profiles)
        self.assertEqual(target.account, "acct")
        self.assertEqual(target.user, "loader")
        self.assertEqual(target.role, "DBT_ROLE")
        self.assertEqual(target.warehouse, "COMPUTE_WH")
        self.assertEqual(target.private_key_path, "/tmp/not-a-real-key.p8")

    def test_attach_creates_file_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "eseotres_dp.duckdb"
            self.assertFalse(path.exists())
            con = duckdb.connect()
            try:
                pull.attach_sink(con, pull.Sink(kind="file", path=str(path)))
                names = {
                    row[0]
                    for row in con.execute(
                        "SELECT database_name FROM duckdb_databases()"
                    ).fetchall()
                }
            finally:
                con.close()
            self.assertTrue(path.exists())
            self.assertIn("eseotres_dp", names)


class ReplaceTests(unittest.TestCase):
    def open_catalog(self, directory: str):
        path = Path(directory) / "eseotres_dp.duckdb"
        con = duckdb.connect()
        pull.attach_sink(con, pull.Sink(kind="file", path=str(path)))
        return con

    def test_creates_only_the_nine_tables_in_order(self):
        seen = []
        source = nine_tables()

        def read(schema, table):
            seen.append((schema, table))
            return [source[(schema, table)]]

        with tempfile.TemporaryDirectory() as directory:
            con = self.open_catalog(directory)
            try:
                pull.copy_tables(con, read)
                rows = con.execute(
                    """
                    SELECT table_schema, table_name
                    FROM information_schema.tables
                    WHERE table_catalog = 'eseotres_dp'
                      AND table_type = 'BASE TABLE'
                    ORDER BY table_schema, table_name
                    """
                ).fetchall()
            finally:
                con.close()
        self.assertEqual(seen, list(pull.TABLES))
        self.assertEqual(
            rows,
            sorted(
                (schema.lower(), table.lower()) for schema, table in pull.TABLES
            ),
        )

    def test_second_run_drops_rows_and_keeps_empty_table(self):
        with tempfile.TemporaryDirectory() as directory:
            con = self.open_catalog(directory)
            try:
                first = {
                    key: arrow({"id": [1, 2]}) for key in pull.TABLES
                }
                pull.copy_tables(con, lambda schema, table: [first[(schema, table)]])
                second = {key: arrow({"id": [1, 2]}) for key in pull.TABLES}
                second[("RAW_IMSS_BIENESTAR", "STG_CAMUNDA")] = arrow({"id": [1]})
                second[("RAW_IMSS_BIENESTAR", "STG_IMSSB_INVOICES")] = arrow(
                    {"id": pa.array([], type=pa.int64())}
                )
                pull.copy_tables(con, lambda schema, table: [second[(schema, table)]])
                kept = con.execute(
                    "SELECT id FROM eseotres_dp.raw_imss_bienestar.stg_camunda ORDER BY id"
                ).fetchall()
                empty_count = con.execute(
                    "SELECT COUNT(*) FROM eseotres_dp.raw_imss_bienestar.stg_imssb_invoices"
                ).fetchone()[0]
            finally:
                con.close()
        self.assertEqual(kept, [(1,)])
        self.assertEqual(empty_count, 0)

    def test_failed_second_table_stops_the_run(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "eseotres_dp.duckdb"
            con = duckdb.connect()
            pull.attach_sink(con, pull.Sink(kind="file", path=str(path)))
            con.execute("CREATE SCHEMA eseotres_dp.raw_imss_bienestar")
            con.execute(
                "CREATE TABLE eseotres_dp.raw_imss_bienestar.stg_imssb_invoices (id BIGINT)"
            )
            con.execute(
                "INSERT INTO eseotres_dp.raw_imss_bienestar.stg_imssb_invoices VALUES (7)"
            )
            con.close()
            profiles = Path(directory) / "profiles.yml"
            profile_yaml(profiles)

            def read(schema, table):
                if table == "STG_IMSSB_INVOICES":
                    raise RuntimeError("missing")
                return [arrow({"id": [1]})]

            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = pull.run(
                    env={"DUCKDB_PATH": str(path)},
                    profiles_path=profiles,
                    read_batches=read,
                )
            check = duckdb.connect()
            pull.attach_sink(check, pull.Sink(kind="file", path=str(path)))
            try:
                first = check.execute(
                    "SELECT id FROM eseotres_dp.raw_imss_bienestar.stg_camunda"
                ).fetchall()
                second = check.execute(
                    "SELECT id FROM eseotres_dp.raw_imss_bienestar.stg_imssb_invoices"
                ).fetchall()
                third = check.execute(
                    """
                    SELECT COUNT(*)
                    FROM information_schema.tables
                    WHERE table_catalog = 'eseotres_dp'
                      AND table_schema = 'raw_imss_bienestar'
                      AND table_name = 'stg_xmls'
                    """
                ).fetchone()[0]
            finally:
                check.close()
        self.assertEqual(code, 1)
        self.assertIn(
            "ESEOTRES_PHARMA.RAW_IMSS_BIENESTAR.STG_IMSSB_INVOICES",
            stderr.getvalue(),
        )
        self.assertEqual(first, [(1,)])
        self.assertEqual(second, [(7,)])
        self.assertEqual(third, 0)


if __name__ == "__main__":
    unittest.main()
