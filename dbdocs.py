#!/usr/bin/env python3
# dbdocs — PostgreSQL schema to Markdown documentation generator. Tables, columns, keys, indexes.
#
# Copyright (c) 2026 S-Tech Solutions — https://stech-sol.com
# SPDX-License-Identifier: MIT
# https://github.com/s-tech-labs/dbdocs · https://labs.stech-sol.com/tools/dbdocs

"""dbdocs — PostgreSQL schema to Markdown documentation generator.

Connects via psql subprocess (no pip dependencies required). Connection
settings come from --db / --db-url and the standard libpq environment
variables (PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE, ...) and
~/.pgpass, exactly as they would for psql itself.
"""

import argparse
import getpass
import os
import shutil
import subprocess
import sys
from datetime import datetime
from urllib.parse import unquote, urlsplit


PROG = "dbdocs"
VERSION = "0.1.1"
DESCRIPTION = ("PostgreSQL schema to Markdown documentation generator. "
               "Tables, columns, keys, indexes.")

BANNER = f"""\
==> S-Tech Labs / {PROG} v{VERSION} <==

  Description:  {DESCRIPTION}
  Repo:         https://github.com/s-tech-labs/{PROG}
  License:      MIT
  Copyright:    (c) 2026 S-Tech Solutions — https://stech-sol.com

  Part of S-Tech Labs — https://labs.stech-sol.com
"""

HELP = f"{PROG} v{VERSION} — {DESCRIPTION}\n" + """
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
"""

# psql output separators. Control characters cannot clash with the "|" or
# newlines that legitimately appear in comments and column defaults.
FIELD_SEP = "\x1f"
RECORD_SEP = "\x1e"

PSQL_TIMEOUT = 30


def find_psql():
    return shutil.which("psql")


def split_db_url(url):
    """Split a connection URI into (uri_without_password, password, dbname).

    The password is removed from the URI so it is never passed on the psql
    command line (where other local users could read it); it is handed to
    psql through the PGPASSWORD environment variable instead. Everything
    else, including query parameters such as sslmode, is kept intact.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("postgresql", "postgres"):
        # Not a URI (e.g. a "host=... dbname=..." conninfo string): pass as-is.
        return url, None, ""
    netloc = parts.netloc
    password = None
    if "@" in netloc:
        userinfo, _, hostinfo = netloc.rpartition("@")
        user, sep, raw_password = userinfo.partition(":")
        if sep:
            password = unquote(raw_password)
        netloc = "%s@%s" % (user, hostinfo) if user else hostinfo
    clean = parts._replace(netloc=netloc).geturl()
    dbname = unquote(parts.path.lstrip("/"))
    return clean, password, dbname


def get_connection_params(args):
    """Work out what to pass to psql.

    Returns a dict with:
      db        database name, used for the document heading
      dbname    value for psql --dbname (a name or a connection URI)
      password  password taken from --db-url, or None
    Host, port and user are left to libpq (PGHOST, PGPORT, PGUSER, ...).
    """
    params = {"db": "", "dbname": "", "password": None}
    if args.db_url:
        dbname, password, db = split_db_url(args.db_url)
        params["dbname"] = dbname
        params["password"] = password
        params["db"] = db or os.environ.get("PGDATABASE", "")
    else:
        params["db"] = args.db or os.environ.get("PGDATABASE", "")
        params["dbname"] = params["db"]
    return params


def _psql_command(psql_path, params, variables):
    cmd = [
        psql_path,
        "--no-psqlrc",            # a user's ~/.psqlrc must not change the output
        "--no-password",          # never hang on a prompt we cannot see
        "--quiet",
        "--tuples-only",
        "--no-align",
        "--field-separator=" + FIELD_SEP,
        "--record-separator=" + RECORD_SEP,
        "--pset=null=",
        "--set=ON_ERROR_STOP=1",
        "--dbname=" + params["dbname"],
        "--file=-",
    ]
    for name, value in sorted(variables.items()):
        # Values are interpolated by psql as :'name', which quotes them as
        # SQL literals. They are never pasted into the SQL text.
        cmd.append("--set=%s=%s" % (name, value))
    return cmd


def run_psql(sql, params, variables=None):
    """Run one SQL statement through psql and return rows as lists of fields."""
    psql_path = find_psql()
    if not psql_path:
        print("Error: psql not found. Install PostgreSQL client tools:", file=sys.stderr)
        print("  sudo apt-get install postgresql-client", file=sys.stderr)
        sys.exit(1)
    if not params.get("dbname") and not params.get("db"):
        print("Error: No database specified.", file=sys.stderr)
        sys.exit(1)
    if not params.get("dbname"):
        params["dbname"] = params["db"]

    cmd = _psql_command(psql_path, params, variables or {})
    env = os.environ.copy()
    env["PGCLIENTENCODING"] = "UTF8"
    env.setdefault("PGCONNECT_TIMEOUT", "10")
    if params.get("password"):
        env["PGPASSWORD"] = params["password"]

    try:
        result = subprocess.run(
            cmd, input=sql, capture_output=True, env=env,
            timeout=PSQL_TIMEOUT, encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        print("Error: psql query timed out.", file=sys.stderr)
        sys.exit(1)

    if result.returncode != 0:
        err = result.stderr.strip()
        if "no password supplied" in err and not params.get("password") \
                and sys.stdin.isatty():
            # Ask once, then reuse the answer for every later query.
            params["password"] = getpass.getpass("Password: ")
            if params["password"]:
                return run_psql(sql, params, variables)
        print("Error: %s" % (err or "psql exited with status %d" % result.returncode),
              file=sys.stderr)
        sys.exit(1)

    out = result.stdout
    if out.endswith("\n"):
        out = out[:-1]
    if not out:
        return []
    return [record.split(FIELD_SEP) for record in out.split(RECORD_SEP)]


def get_tables(params, schema, table_filter=None):
    """Get list of tables with comments."""
    names = []
    if table_filter:
        names = [t.strip() for t in table_filter.split(",") if t.strip()]
    sql = """
        SELECT
            c.relname AS table_name,
            pg_catalog.obj_description(c.oid, 'pg_class') AS table_comment
        FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p')
          AND n.nspname = :'schema'
          AND (:'tables' = '' OR c.relname = ANY (pg_catalog.string_to_array(:'tables', ',')))
        ORDER BY c.relname;
    """
    rows = run_psql(sql, params, {"schema": schema, "tables": ",".join(names)})
    tables = []
    for row in rows:
        comment = row[1] if len(row) > 1 and row[1] != "" else None
        tables.append({"name": row[0], "comment": comment})
    return tables


def get_columns(params, schema, table_name):
    """Get columns for a table."""
    sql = """
        SELECT
            a.attname,
            pg_catalog.format_type(a.atttypid, a.atttypmod),
            CASE WHEN a.attnotnull THEN 'NO' ELSE 'YES' END,
            pg_catalog.pg_get_expr(d.adbin, d.adrelid),
            pg_catalog.col_description(a.attrelid, a.attnum)
        FROM pg_catalog.pg_attribute a
        JOIN pg_catalog.pg_class c ON c.oid = a.attrelid
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
        WHERE n.nspname = :'schema'
          AND c.relname = :'table'
          AND a.attnum > 0
          AND NOT a.attisdropped
        ORDER BY a.attnum;
    """
    rows = run_psql(sql, params, {"schema": schema, "table": table_name})
    columns = []
    for row in rows:
        if len(row) >= 4:
            columns.append({
                "name": row[0],
                "type": row[1],
                "nullable": row[2],
                "default": row[3],
                "description": row[4] if len(row) > 4 else "",
            })
    return columns


def get_primary_keys(params, schema, table_name):
    """Get primary key column names, in key order."""
    sql = """
        SELECT a.attname
        FROM pg_catalog.pg_index i
        JOIN pg_catalog.pg_class c ON c.oid = i.indrelid
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        CROSS JOIN LATERAL pg_catalog.unnest(i.indkey::pg_catalog.int2[])
            WITH ORDINALITY AS k(attnum, ord)
        JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.attnum
        WHERE n.nspname = :'schema'
          AND c.relname = :'table'
          AND i.indisprimary
        ORDER BY k.ord;
    """
    rows = run_psql(sql, params, {"schema": schema, "table": table_name})
    return [row[0] for row in rows if row and row[0]]


def get_foreign_keys(params, schema, table_name):
    """Get foreign key constraints, one entry per constraint."""
    sql = """
        SELECT
            a.attname,
            fn.nspname,
            fc.relname,
            fa.attname,
            CASE con.confupdtype WHEN 'a' THEN 'NO ACTION' WHEN 'r' THEN 'RESTRICT'
                WHEN 'c' THEN 'CASCADE' WHEN 'n' THEN 'SET NULL' WHEN 'd' THEN 'SET DEFAULT' END,
            CASE con.confdeltype WHEN 'a' THEN 'NO ACTION' WHEN 'r' THEN 'RESTRICT'
                WHEN 'c' THEN 'CASCADE' WHEN 'n' THEN 'SET NULL' WHEN 'd' THEN 'SET DEFAULT' END,
            con.conname
        FROM pg_catalog.pg_constraint con
        JOIN pg_catalog.pg_class c ON c.oid = con.conrelid
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_catalog.pg_class fc ON fc.oid = con.confrelid
        JOIN pg_catalog.pg_namespace fn ON fn.oid = fc.relnamespace
        CROSS JOIN LATERAL ROWS FROM (
            pg_catalog.unnest(con.conkey), pg_catalog.unnest(con.confkey)
        ) WITH ORDINALITY AS k(attnum, fattnum, ord)
        JOIN pg_catalog.pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.attnum
        JOIN pg_catalog.pg_attribute fa ON fa.attrelid = con.confrelid AND fa.attnum = k.fattnum
        WHERE con.contype = 'f'
          AND n.nspname = :'schema'
          AND c.relname = :'table'
        ORDER BY con.conname, k.ord;
    """
    rows = run_psql(sql, params, {"schema": schema, "table": table_name})
    fks = {}
    for row in rows:
        if len(row) >= 7:
            name = row[6]
            if name not in fks:
                fks[name] = {
                    "columns": [],
                    "ref_table": "%s.%s" % (row[1], row[2]) if row[1] != schema else row[2],
                    "ref_columns": [],
                    "update_rule": row[4],
                    "delete_rule": row[5],
                    "constraint": name,
                }
            fks[name]["columns"].append(row[0])
            fks[name]["ref_columns"].append(row[3])
    result = []
    for fk in fks.values():
        fk["column"] = ", ".join(fk["columns"])
        fk["ref_column"] = ", ".join(fk["ref_columns"])
        result.append(fk)
    return result


def get_indexes(params, schema, table_name):
    """Get non-primary indexes for a table, with key columns in index order."""
    sql = """
        SELECT
            i.relname AS index_name,
            ix.indisunique,
            pg_catalog.pg_get_indexdef(ix.indexrelid, k.n, true)
        FROM pg_catalog.pg_index ix
        JOIN pg_catalog.pg_class t ON t.oid = ix.indrelid
        JOIN pg_catalog.pg_namespace n ON n.oid = t.relnamespace
        JOIN pg_catalog.pg_class i ON i.oid = ix.indexrelid
        CROSS JOIN LATERAL pg_catalog.generate_series(1, ix.indnkeyatts) AS k(n)
        WHERE n.nspname = :'schema'
          AND t.relname = :'table'
          AND NOT ix.indisprimary
        ORDER BY i.relname, k.n;
    """
    rows = run_psql(sql, params, {"schema": schema, "table": table_name})
    index_map = {}
    for row in rows:
        if len(row) >= 3:
            idx_name = row[0]
            if idx_name not in index_map:
                index_map[idx_name] = {"name": idx_name, "unique": row[1] == "t", "columns": []}
            index_map[idx_name]["columns"].append(row[2])
    return list(index_map.values())


def get_enum_types(params, schema):
    """Get enum types defined in the schema."""
    sql = """
        SELECT
            t.typname AS enum_name,
            e.enumlabel AS enum_value
        FROM pg_catalog.pg_type t
        JOIN pg_catalog.pg_enum e ON t.oid = e.enumtypid
        JOIN pg_catalog.pg_namespace n ON n.oid = t.typnamespace
        WHERE n.nspname = :'schema'
        ORDER BY t.typname, e.enumsortorder;
    """
    rows = run_psql(sql, params, {"schema": schema})
    enum_map = {}
    for row in rows:
        if len(row) >= 2:
            enum_name = row[0]
            if enum_name not in enum_map:
                enum_map[enum_name] = {"name": enum_name, "values": []}
            enum_map[enum_name]["values"].append(row[1])
    return list(enum_map.values())


def md_cell(text):
    """Make text safe for a Markdown table cell (no pipes, no line breaks)."""
    text = str(text).replace("|", "\\|")
    return " ".join(text.split()) if ("\n" in text or "\r" in text) else text


def md_inline(text):
    """Collapse text to one line (for headings and italic comments)."""
    return " ".join(str(text).split())


def md_code(text):
    """Render text as inline code, even if it contains backticks."""
    text = md_inline(text)
    if "`" in text:
        return "`` %s ``" % text
    return "`%s`" % text


def generate_markdown(params, args):
    """Generate and output the Markdown documentation."""
    schema = args.schema or "public"

    # Get all enums
    enums = get_enum_types(params, schema)

    # Get tables
    tables = get_tables(params, schema, table_filter=args.tables)

    if args.tables:
        wanted = [t.strip() for t in args.tables.split(",") if t.strip()]
        found = {t["name"] for t in tables}
        for name in wanted:
            if name not in found:
                print("Warning: table not found in schema %s: %s" % (schema, name),
                      file=sys.stderr)
    elif not tables:
        print("Warning: no tables found in schema %s" % schema, file=sys.stderr)

    lines = []
    lines.append("# %s Schema" % md_inline(params["db"]))
    lines.append("")
    lines.append("Generated: %s" % datetime.now().strftime("%Y-%m-%d"))
    lines.append("")

    # Enums section
    if enums:
        lines.append("## Enum Types")
        lines.append("")
        for enum in enums:
            lines.append("### %s" % md_inline(enum["name"]))
            lines.append("")
            for val in enum["values"]:
                lines.append("- %s" % md_code(val))
            lines.append("")
        lines.append("---")
        lines.append("")

    for table in tables:
        tname = table["name"]
        lines.append("## %s" % md_inline(tname))
        lines.append("")
        if table["comment"]:
            lines.append("*%s*" % md_inline(table["comment"]))
            lines.append("")

        # Columns. --compact drops the Default and Description columns of the
        # table when no row has a value in them.
        columns = get_columns(params, schema, tname)
        headers = ["Column", "Type", "Nullable", "Default", "Description"]
        keys = ["name", "type", "nullable", "default", "description"]
        if args.compact:
            for header, key in (("Default", "default"), ("Description", "description")):
                if not any(col[key] for col in columns):
                    headers.remove(header)
                    keys.remove(key)
        if columns:
            lines.append("| %s |" % " | ".join(headers))
            lines.append("|%s|" % "|".join("-" * (len(h) + 2) for h in headers))
            for col in columns:
                lines.append("| %s |" % " | ".join(md_cell(col[k]) for k in keys))
            lines.append("")

        # Primary key
        pks = get_primary_keys(params, schema, tname)
        if pks:
            lines.append("**Primary Key:** %s" % ", ".join(pks))
            lines.append("")

        # Foreign keys
        fks = get_foreign_keys(params, schema, tname)
        if fks:
            for fk in fks:
                lines.append("**Foreign Key:** %s -> %s(%s) [%s/%s]" % (
                    fk["column"], fk["ref_table"], fk["ref_column"],
                    fk["delete_rule"], fk["update_rule"],
                ))
            lines.append("")

        # Indexes
        indexes = get_indexes(params, schema, tname)
        if indexes:
            for idx in indexes:
                unique_str = " (UNIQUE)" if idx["unique"] else ""
                cols_str = ", ".join(md_inline(c) for c in idx["columns"])
                lines.append("**Indexes:** %s%s on (%s)" % (idx["name"], unique_str, cols_str))
            lines.append("")

        lines.append("---")
        lines.append("")

    output = "\n".join(lines)

    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(output)
                f.write("\n")
        except OSError as e:
            sys.stderr.write("%s: cannot write %s: %s\n" % (PROG, args.output, e.strerror or e))
            sys.exit(1)
        print("Written to %s" % args.output)
    else:
        print(output)


class CliParser(argparse.ArgumentParser):
    """argparse with the hand-written help text and house-style usage errors."""

    def print_help(self, file=None):
        (file or sys.stdout).write(HELP)

    def error(self, message):
        sys.stderr.write(f"{PROG}: {message}\nRun '{PROG} --help' for usage.\n")
        sys.exit(2)


class PrintAndExit(argparse.Action):
    """-h/--help and -V/--version: print a fixed text to stdout and exit 0."""

    def __init__(self, option_strings, text, dest=argparse.SUPPRESS,
                 default=argparse.SUPPRESS, help=None):
        super().__init__(option_strings=option_strings, dest=dest,
                         default=default, nargs=0, help=help)
        self.text = text

    def __call__(self, parser, namespace, values, option_string=None):
        sys.stdout.write(self.text)
        parser.exit()


def main():
    parser = CliParser(prog=PROG, add_help=False)
    parser.add_argument("-h", "--help", action=PrintAndExit, text=HELP)
    parser.add_argument("-V", "--version", action=PrintAndExit, text=BANNER)
    parser.add_argument("--db", "-d")
    parser.add_argument("--db-url")
    parser.add_argument("--output", "-o")
    parser.add_argument("--compact", "-c", action="store_true")
    parser.add_argument("--tables", "-t")
    parser.add_argument("--schema", "-s", default="public")

    args = parser.parse_args()
    params = get_connection_params(args)

    if not params["db"]:
        parser.error("No database specified. Set PGDATABASE env var or use --db / --db-url.")

    generate_markdown(params, args)


if __name__ == "__main__":
    main()
