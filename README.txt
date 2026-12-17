dbdocs 0.1.1
PostgreSQL schema to Markdown documentation generator. Tables, columns, keys,
indexes.

Connects to a PostgreSQL database and generates a complete Markdown document
of the schema. Includes all tables with columns (name, type, nullable,
default, description), primary keys, foreign keys, indexes, and enum types.
Uses psql under the hood — no Python database drivers needed. Output to stdout
or file. Perfect for onboarding new team members, code review, and README
documentation.

  Version:   0.1.1
  Language:  Python
  Platform:  Linux, with Python 3.10 or newer
  Licence:   MIT
  Manual:    https://labs.stech-sol.com/tools/dbdocs
  Source:    https://github.com/s-tech-labs/dbdocs

FEATURES
  - Full schema to Markdown: tables, columns, types, defaults
  - Primary keys, foreign keys, and indexes in output
  - Enum type documentation
  - Compact mode omitting empty columns
  - Per-table and per-schema filtering

INSTALL
  curl -LO https://labs.stech-sol.com/downloads/dbdocs/0.1.1/dbdocs_0.1.1.tar.gz
  tar xzf dbdocs_0.1.1.tar.gz
  chmod +x dbdocs/dbdocs.py
  sudo ln -s $PWD/dbdocs/dbdocs.py /usr/local/bin/dbdocs

  Check the download against the published SHA-256 checksums:
    curl -LO https://labs.stech-sol.com/downloads/dbdocs/0.1.1/dbdocs_0.1.1_checksums.txt
    sha256sum --check --ignore-missing dbdocs_0.1.1_checksums.txt

USAGE
  dbdocs v0.1.1 — PostgreSQL schema to Markdown documentation generator. Tables, columns, keys, indexes.

  Usage:
    dbdocs [options] --db <NAME>
    dbdocs [options] --db-url <URI>

  Options:
    -d, --db <NAME>         Database name (default: $PGDATABASE)
    -o, --output <FILE>     Write to file instead of stdout
    -c, --compact           Omit empty columns (Default and Description when no
                            column has one)
    -t, --tables <LIST>     Comma-separated tables to document (default: all)
    -s, --schema <NAME>     Schema name (default: public)
        --db-url <URI>      Connection URI instead of --db (for example
                            postgresql://user@host:5432/db?sslmode=require)
    -h, --help              Show this help and exit
    -V, --version           Show version and licence and exit

  Examples:
    dbdocs --db mydatabase
    dbdocs --db mydatabase --output SCHEMA.md --tables users,orders
    dbdocs --db-url 'postgresql://app@db.internal:5432/shop?sslmode=require' -c
    PGDATABASE=shop dbdocs --schema billing --compact

  Notes:
    Needs psql (PostgreSQL client tools) on PATH. Host, port, user and password
    come from the usual libpq settings (PGHOST, PGPORT, PGUSER, PGPASSWORD,
    ~/.pgpass), as for psql. Prefer PGPASSWORD or ~/.pgpass over a password in
    the URI; one given in the URI is passed to psql through the environment,
    never on its command line.

  Exit status:
    0  Documentation written
    1  psql not found, or the connection or a query failed
    2  Usage error (bad option or argument, or no database given)

  Manual: https://labs.stech-sol.com/tools/dbdocs

REQUIREMENTS
  - Python 3.10 or newer, standard library only.
  - Dependencies: stdlib + psql (system) — subprocess, urllib

BUILD FROM SOURCE
  git clone https://github.com/s-tech-labs/dbdocs.git
  cd dbdocs
  chmod +x dbdocs.py
  ./dbdocs.py --version

TEST
  python3 -m unittest -v

LICENCE
  MIT. Copyright (c) 2026 S-Tech Solutions. See LICENSE.

---
Part of S-Tech Labs (https://labs.stech-sol.com), the open source side of
S-Tech Solutions (https://stech-sol.com). For work bigger than a small tool,
Corporate IO (https://corporate-io.com) is S-Tech's custom software house.
