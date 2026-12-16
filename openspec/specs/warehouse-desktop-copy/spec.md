# warehouse-desktop-copy Specification

## Purpose

Copies a fixed set of IMSS Bienestar Snowflake tables into DuckDB or MotherDuck so an analyst can query them on the desktop.

## Requirements

### Requirement: Copy only the listed tables
The pull MUST copy exactly these tables from Snowflake database `ESEOTRES_PHARMA` and no others: `RAW_IMSS_BIENESTAR.STG_CAMUNDA`, `RAW_IMSS_BIENESTAR.STG_IMSSB_INVOICES`, `RAW_IMSS_BIENESTAR.STG_XMLS`, `RAW_IMSS_BIENESTAR.STG_IMSB_PAYMENTS`, `RAW_IMSS_BIENESTAR.STG_IMSSB_PENALTIES`, `RAW_IMSS_BIENESTAR.STG_SAGI`, `WRK_IMSS_BIENESTAR.SAGI_SNAPSHOT`, `WRK_IMSS_BIENESTAR.WRK_IMSSB_INTEGRATION`, and `WRK_IMSS_BIENESTAR.WRK_IMSSB_TRACKING`.

#### Scenario: All nine tables are readable
- **WHEN** the operator runs the pull and each listed table can be selected
- **THEN** each listed table is present in the destination with the rows returned by `SELECT *`

#### Scenario: A Snowflake table is outside the list
- **WHEN** a table exists in `ESEOTRES_PHARMA` and is not one of the nine listed tables
- **THEN** the pull does not create that table in the destination

### Requirement: Keep schema and table names under eseotres_dp
The pull MUST write each table into database `eseotres_dp`, with the source schema name and table name lowercased.

#### Scenario: A raw table is copied
- **WHEN** `ESEOTRES_PHARMA.RAW_IMSS_BIENESTAR.STG_CAMUNDA` is copied
- **THEN** its rows are queryable as `eseotres_dp.raw_imss_bienestar.stg_camunda`

#### Scenario: A work table is copied
- **WHEN** `ESEOTRES_PHARMA.WRK_IMSS_BIENESTAR.WRK_IMSSB_INTEGRATION` is copied
- **THEN** its rows are queryable as `eseotres_dp.wrk_imss_bienestar.wrk_imssb_integration`

### Requirement: Replace each table on every run
Each run MUST replace the destination table with the current `SELECT *` result from Snowflake. Rows no longer present in Snowflake MUST be absent after that run. A listed table that returns zero rows MUST still exist in the destination.

#### Scenario: A row disappears upstream
- **WHEN** a row was present in a destination table after the previous pull and is no longer returned by Snowflake
- **THEN** that row is absent from the destination table after the next successful pull of that table

#### Scenario: The source table is empty
- **WHEN** a listed table returns zero rows
- **THEN** the destination table exists and contains zero rows

### Requirement: Select a local file or MotherDuck
The operator MUST set `DUCKDB_PATH` in `.env` to a file path or to `md:eseotres_dp`. A file path that does not exist MUST be created. MotherDuck MUST be used when `DUCKDB_PATH` is `md:eseotres_dp` and `MOTHERDUCK_TOKEN` is set.

#### Scenario: The local file does not exist yet
- **WHEN** `DUCKDB_PATH` names a DuckDB file that is not on disk
- **THEN** the pull creates that file and writes the tables into database `eseotres_dp`

#### Scenario: MotherDuck is selected
- **WHEN** `DUCKDB_PATH` is `md:eseotres_dp` and `MOTHERDUCK_TOKEN` is set
- **THEN** the pull writes the tables into MotherDuck database `eseotres_dp`

#### Scenario: MotherDuck is selected without a token
- **WHEN** `DUCKDB_PATH` is `md:eseotres_dp` and `MOTHERDUCK_TOKEN` is unset or empty
- **THEN** the pull fails before replacing any destination table

### Requirement: Authenticate with the dbt Snowflake profile
The pull MUST read Snowflake using dbt profile `eseotres_project`, target `dev`.

#### Scenario: The profile target is available
- **WHEN** profile `eseotres_project` target `dev` is configured
- **THEN** the pull selects the listed tables with that target's user and role

#### Scenario: The profile target is missing
- **WHEN** profile `eseotres_project` or target `dev` is missing
- **THEN** the pull fails before replacing any destination table

### Requirement: Stop when a listed table cannot be read
The pull MUST fail when a listed table is missing or not selectable, and MUST name that table. Tables not yet replaced in that run MUST stay as they were.

#### Scenario: One listed table is missing
- **WHEN** a listed table cannot be selected and earlier tables in the same run have not been replaced
- **THEN** the pull exits unsuccessfully, names the table, and does not replace the remaining tables

### Requirement: Leave the dbt project behavior unchanged
The pull MUST NOT modify dbt model SQL, snapshots, macros, or `dbt_project.yml`.

#### Scenario: The pull finishes
- **WHEN** the pull exits, successfully or unsuccessfully
- **THEN** those dbt files are unchanged
