# Proposal

## Why

Desktop analysis of IMSS Bienestar still requires a live Snowflake session. Analysts need the current raw and work tables in a local DuckDB file or a MotherDuck database so they can query them offline and answer business questions without changing how those tables are built.

## What Changes

- Add a pull that copies nine Snowflake tables into database `eseotres_dp`, keeping each source schema and table name (lowercased).
- Recreate each destination table on every run (`SELECT *`, full replace).
- Let the operator choose the sink in `.env`: a DuckDB file created when missing, or MotherDuck via `md:eseotres_dp` and `MOTHERDUCK_TOKEN`.
- Authenticate to Snowflake with the existing dbt profile `eseotres_project`, target `dev` (role `DBT_ROLE`).
- Leave every existing dbt model, snapshot, macro, and `dbt_project.yml` behavior unchanged.
- Leave the pub layer and any Snowflake table outside the nine-table list out of this slice.

## Capabilities

### New Capabilities

- `warehouse-desktop-copy`: Copy a fixed set of Snowflake raw and work tables into DuckDB or MotherDuck for desktop querying, with a full replace on each run.

### Modified Capabilities

- None.

## Impact

- New pull entry point beside the dbt project. No edits to model SQL.
- New runtime dependencies for DuckDB (and MotherDuck when that sink is selected). Snowflake access reuses `dbt-snowflake` and `~/.dbt/profiles.yml`.
- Operator config is a gitignored `.env` under `sales_government_data_product/`.
- Destination catalog is `eseotres_dp`, not `ESEOTRES_PHARMA`. Schemas `raw_imss_bienestar` and `wrk_imss_bienestar` hold the copied tables.
- Source tables must already exist in Snowflake and be selectable by `DBT_ROLE`. `SAGI_SNAPSHOT` and `WRK_IMSSB_TRACKING` are not defined as model files in this repo; the pull still reads them from Snowflake.
