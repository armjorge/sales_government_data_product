# Tasks

## 1. Dependencies

- [x] 1.1 Add `duckdb` and `python-dotenv` to `pyproject.toml` and install them into the project environment. Verify `python -c "import duckdb, dotenv"` succeeds with that environment, and verify `dbt-snowflake` remains a dependency.

## 2. Sink and profile gates

- [x] 2.1 In `sales_government_data_product/pull_desktop_copy.py`, load `.env` from that directory and accept `DUCKDB_PATH` as a file path or `md:eseotres_dp`. Document both forms and `MOTHERDUCK_TOKEN` in the module docstring. Verify a unit test fails the run before any DuckDB attach when the path is `md:eseotres_dp` and the token is missing or empty, and that a file path is accepted.
- [x] 2.2 Read `~/.dbt/profiles.yml` output `eseotres_project.dev` (`account`, `user`, `role`, `warehouse`, `private_key_path`) without printing secret values. Verify a unit test against a temporary profiles file fails before any attach when the profile or target `dev` is missing, and returns those fields when the target exists.
- [x] 2.3 Attach the sink on an in-memory connection as catalog `eseotres_dp` (`ATTACH` the file path, or `INSTALL`/`LOAD` motherduck and `ATTACH 'md:eseotres_dp'` only for an `md:` path). Verify a unit test with a temporary file path creates the file and resolves `eseotres_dp` as the catalog name.

## 3. Table replace

- [x] 3.1 Replace tables from an Arrow source in this order, lowercased under `eseotres_dp`: `raw_imss_bienestar.stg_camunda`, `stg_imssb_invoices`, `stg_xmls`, `stg_imsb_payments`, `stg_imssb_penalties`, `stg_sagi`, then `wrk_imss_bienestar.sagi_snapshot`, `wrk_imssb_integration`, `wrk_imssb_tracking`. Each table is `CREATE OR REPLACE` inside its own transaction. Verify a unit test fed by in-memory Arrow (no Snowflake) creates only those nine tables and no extra table.
- [x] 3.2 Full-replace each table with the current Arrow result, including a zero-row result. Verify a unit test whose second run drops a row and empties another table shows the dropped row gone and the empty table still present with zero rows.
- [x] 3.3 When a listed read fails, name `database.schema.table`, exit non-zero, and do not start later tables. The failed transaction keeps the previous copy of that table. Verify a unit test whose second table raises leaves the first table replaced, the second table unchanged, and the third table absent.

## 4. Snowflake pull

- [x] 4.1 Read each listed table with `SELECT *` from `ESEOTRES_PHARMA.<schema>.<table>` through the profile's key-pair connection, streamed as Arrow into the replace path from group 3. Verify `git diff` shows no changes under `sales_government_data_product/models`, `snapshots`, `macros`, or `dbt_project.yml`.
- [x] 4.2 Run the command from `sales_government_data_product/` with `DUCKDB_PATH` set to a new local file. Verify the file is created and a DuckDB query returns rows from `eseotres_dp.raw_imss_bienestar.stg_camunda` and `eseotres_dp.wrk_imss_bienestar.wrk_imssb_integration`, and that one `stg_xmls` value and one timestamp column are queryable rather than dropped.
