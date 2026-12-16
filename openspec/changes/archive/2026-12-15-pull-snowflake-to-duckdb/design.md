# Design

## Context

See proposal.md for why this pull exists. The dbt project `sales_government_data_product` builds into Snowflake database `ESEOTRES_PHARMA` through profile `eseotres_project` (target `dev`, role `DBT_ROLE`, key-pair auth in `~/.dbt/profiles.yml`). `.env` is already gitignored inside `sales_government_data_product/`. A Snowflake CLI connection exists for the same account and is not the login this repo runs. `dbt-snowflake` is already a dependency. There is no DuckDB dependency yet.

Behavior is specified in `specs/warehouse-desktop-copy/spec.md`. This document records how that behavior is built.

## Goals / Non-Goals

**Goals:**

- One command that validates the sink and the dbt profile before it replaces any table, then full-replaces the nine listed tables.
- Preserve Snowflake values well enough to query on the desktop, including semi-structured columns, by loading Arrow rather than CSV.
- Keep Snowflake secrets in the existing dbt profile. The new `.env` holds only the sink.

**Non-Goals:**

- Incremental merges, schema discovery, the pub layer, and scheduling.
- A second dbt project or any change to model SQL, snapshots, macros, or `dbt_project.yml`.
- Using the Snowflake CLI as the read path.

## Decisions

### A small Python command, not a dbt model

The pull is a script at `sales_government_data_product/pull_desktop_copy.py`, run from that directory so it loads the gitignored `.env` there. It is not a model, so `dbt run` cannot execute it and cannot rewrite it.

Alternative: teach dbt-duckdb to read Snowflake. That adapter does not query Snowflake, and a second project would sit beside the models the operator asked to leave alone. Alternative: `snow sql` to CSV. That flattens VARIANT and XML and adds a second login. Rejected.

### Read Snowflake through the dbt profile

Load `~/.dbt/profiles.yml`, use output `eseotres_project.dev` (`account`, `user`, `role`, `warehouse`, `private_key_path`). Fully qualify every `SELECT *` as `ESEOTRES_PHARMA.<schema>.<table>`. Do not print the key path or key material.

The connector already installed with `dbt-snowflake` is the client. Stream each table with Arrow batches.

### One sink variable

`DUCKDB_PATH` is either a filesystem path or the literal `md:eseotres_dp`. The documented local path is `eseotres_dp.duckdb`.

Open an in-memory DuckDB connection, then attach the sink under the catalog name `eseotres_dp`:

- File path: `ATTACH '<path>' AS eseotres_dp`. DuckDB creates the file when it is missing.
- MotherDuck: `INSTALL motherduck`, `LOAD motherduck`, then `ATTACH 'md:eseotres_dp' AS eseotres_dp`. The MotherDuck client reads `MOTHERDUCK_TOKEN` from the environment.

Both sinks then share `CREATE SCHEMA IF NOT EXISTS eseotres_dp.<schema>` and `CREATE OR REPLACE TABLE eseotres_dp.<schema>.<table>`.

Validate before any attach. If the path is `md:eseotres_dp` and `MOTHERDUCK_TOKEN` is missing or empty, exit with an error and do not open a write connection. If profile `eseotres_project` or target `dev` is missing, exit the same way.

Alternative considered: connect straight to the file and hope the catalog name matches the file stem. DuckDB often names that catalog `main`, which would break the three-part names in the spec. Attaching as `eseotres_dp` makes the name explicit for both sinks.

### Replace one table at a time, in list order

For each listed table, in the order in the spec: fetch Arrow, then in one DuckDB transaction `CREATE SCHEMA IF NOT EXISTS` and `CREATE OR REPLACE TABLE ... AS SELECT * FROM` the registered Arrow batch reader. Commit only after that table loads. A failure names `database.schema.table`, exits non-zero, and does not start later tables. Tables already committed in that run stay replaced. The table that failed the transaction keeps its previous contents.

Lowercase schema and table identifiers so they match the spec without quoted identifiers.

### Dependencies

Add `duckdb` and `python-dotenv` to `pyproject.toml`. Do not add a Snowflake client beyond what `dbt-snowflake` already installs. Load the MotherDuck extension only for an `md:` path.

## Risks / Trade-offs

- [Each run scans every listed table in Snowflake] → Accepted. The slice is a full replace. The script uses the profile warehouse and does not add its own warehouse.
- [A failure midway refreshes only the tables already committed] → The error names the table that stopped the run. Earlier tables match Snowflake. Later tables stay on the previous copy. There is no all-or-nothing transaction across Snowflake and DuckDB.
- [`SAGI_SNAPSHOT` or `WRK_IMSSB_TRACKING` may be absent in Snowflake] → The pull fails and names the missing table. It does not skip.
- [VARIANT, XML, and timestamps may not round-trip through Arrow] → Load Arrow, then check one non-empty `STG_XMLS` value and one timestamp are queryable in DuckDB during implementation. If a type lands as a string, keep it queryable and record the mapping in the script's comment only if a column would otherwise be dropped.
- [MotherDuck token and the Snowflake private key are secrets] → Token stays in the gitignored `.env`. The key stays in the dbt profile. The script logs table names and row counts only.
- [MotherDuck extension install needs network on first `md:` run] → Local file mode does not install it.

## Migration Plan

1. Add the dependencies and the script. Do not change dbt SQL.
2. Operator creates `sales_government_data_product/.env` with `DUCKDB_PATH` and, for MotherDuck, `MOTHERDUCK_TOKEN`.
3. First successful run creates the file or the MotherDuck database and the two schemas.
4. Rollback is local: delete the DuckDB file, or drop `eseotres_dp` in MotherDuck. Snowflake and the dbt project stay as they were.

## Open Questions

None. Type-mapping surprises are handled during implementation inside the Arrow decision above. They do not change the table list, the sink, or the full-replace behavior.
