Welcome to your new dbt project!

### Using the starter project

Try running the following commands:
- dbt run
- dbt test


### Resources:
- Learn more about dbt [in the docs](https://docs.getdbt.com/docs/introduction)
- Check out [Discourse](https://discourse.getdbt.com/) for commonly asked questions and answers
- Join the [chat](https://community.getdbt.com/) on Slack for live discussions and support
- Find [dbt events](https://events.getdbt.com) near you
- Check out [the blog](https://blog.getdbt.com/) for the latest news on dbt's development and best practices

## Desktop Snowflake copy

`pull_desktop_copy.py` copies these nine tables from Snowflake database
`ESEOTRES_PHARMA` into DuckDB or MotherDuck: the six tables in
`RAW_IMSS_BIENESTAR` (`STG_CAMUNDA`, `STG_IMSSB_INVOICES`, `STG_XMLS`,
`STG_IMSB_PAYMENTS`, `STG_IMSSB_PENALTIES`, `STG_SAGI`) and the three tables in
`WRK_IMSS_BIENESTAR` (`SAGI_SNAPSHOT`, `WRK_IMSSB_INTEGRATION`,
`WRK_IMSSB_TRACKING`). Destination schema and table names are lowercased under
`eseotres_dp`. Each copied table is replaced with the current Snowflake data;
the script prints the source and destination table names and row counts.

### Configure the destination

The script reads a `.env` file next to `pull_desktop_copy.py`
(`sales_government_data_product/.env`). Variables exported in the shell also
work and take precedence over values in `.env`.

For a local DuckDB file, put this in `.env`:

```dotenv
DUCKDB_PATH=./eseotres_dp.duckdb
```

For MotherDuck, use the database name after `md:` and set a token:

```dotenv
DUCKDB_PATH=md:eseotres_dp
MOTHERDUCK_TOKEN=your_motherduck_token
```

The destination database for this script is `eseotres_dp`, so use
`md:eseotres_dp`--not bare `md:` or another `md:<database_name>`. Keep the token
private and do not commit it.

Alternatively, set the values in the terminal before running the script from
this directory:

```sh
export DUCKDB_PATH="md:eseotres_dp"
export MOTHERDUCK_TOKEN="your_motherduck_token"
python pull_desktop_copy.py
```

For a local file, export `DUCKDB_PATH="./eseotres_dp.duckdb"` instead; omit
`MOTHERDUCK_TOKEN`.

### Configure Snowflake access and run

Snowflake credentials are read from `~/.dbt/profiles.yml`, profile
`eseotres_project`, target `dev`. That target must provide `account`, `user`,
`role`, `warehouse`, and `private_key_path`; `private_key_passphrase` is
optional. From the directory containing the script, run:

```sh
python pull_desktop_copy.py
```
