#!/usr/bin/env python3
# Tests for dbdocs: psql calls, catalogue parsing, Markdown output and the command line.
#
# Copyright (c) 2026 S-Tech Solutions — https://stech-sol.com
# SPDX-License-Identifier: MIT

"""The tests never need a PostgreSQL server: a small fake `psql` script is put
on PATH and answers the catalogue queries with canned rows, while recording
the command line, environment and SQL it was given.
"""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "dbdocs.py")
sys.path.insert(0, HERE)

import dbdocs  # noqa: E402

FS = dbdocs.FIELD_SEP
RS = dbdocs.RECORD_SEP

BANNER = (
    "==> S-Tech Labs / dbdocs v0.1.1 <==\n"
    "\n"
    "  Description:  PostgreSQL schema to Markdown documentation generator. "
    "Tables, columns, keys, indexes.\n"
    "  Repo:         https://github.com/s-tech-labs/dbdocs\n"
    "  License:      MIT\n"
    "  Copyright:    (c) 2026 S-Tech Solutions \u2014 https://stech-sol.com\n"
    "\n"
    "  Part of S-Tech Labs \u2014 https://labs.stech-sol.com\n"
)
HELP_FIRST_LINE = ("dbdocs v0.1.1 \u2014 PostgreSQL schema to Markdown documentation "
                   "generator. Tables, columns, keys, indexes.\n")
USAGE_HINT = "Run 'dbdocs --help' for usage.\n"

# A fake psql: answers by query type and logs what it was asked.
FAKE_PSQL = r'''#!{python}
import json, os, sys
args = sys.argv[1:]
sql = sys.stdin.read()
variables = dict(a[len("--set="):].split("=", 1) for a in args if a.startswith("--set="))
with open(os.environ["FAKE_PSQL_LOG"], "a") as log:
    log.write(json.dumps({{"argv": args, "sql": sql, "vars": variables,
                          "pgpassword": os.environ.get("PGPASSWORD")}}) + "\n")
if os.environ.get("FAKE_PSQL_FAIL"):
    sys.stderr.write(os.environ["FAKE_PSQL_FAIL"] + "\n")
    sys.exit(2)
data = json.loads(os.environ["FAKE_PSQL_DATA"])
table = variables.get("table", "")
if "pg_enum" in sql:
    key = "enums"
elif "relkind" in sql:
    key = "tables"
elif "format_type" in sql:
    key = "columns:" + table
elif "indnkeyatts" in sql:
    key = "indexes:" + table
elif "indkey" in sql:
    key = "pks:" + table
elif "contype" in sql:
    key = "fks:" + table
else:
    key = "?"
rows = data.get(key, [])
if rows:
    sys.stdout.write("\x1e".join("\x1f".join(r) for r in rows) + "\n")
'''

# A small shop schema, as the catalogue queries would return it.
SHOP = {
    "enums": [["order_status", "pending"], ["order_status", "paid"], ["order_status", "shipped"]],
    "tables": [["orders", "Customer orders | one per checkout"], ["users", ""]],
    "columns:users": [
        ["id", "uuid", "NO", "gen_random_uuid()", "Primary key"],
        ["email", "character varying(255)", "NO", "", "Login email\nlower-cased"],
        ["name", "text", "YES", "", ""],
    ],
    "pks:users": [["id"]],
    "fks:users": [],
    "indexes:users": [["users_email_key", "t", "lower((email)::text)"]],
    "columns:orders": [
        ["region", "text", "NO", "", ""],
        ["id", "uuid", "NO", "gen_random_uuid()", ""],
        ["user_id", "uuid", "YES", "", ""],
        ["status", "order_status", "NO", "'pending'::order_status", ""],
        ["note", "text", "YES", "'a|b'::text", ""],
    ],
    "pks:orders": [["region"], ["id"]],
    "fks:orders": [["user_id", "public", "users", "id", "NO ACTION", "CASCADE", "orders_user_id_fkey"]],
    "indexes:orders": [["orders_status_region_idx", "f", "status"],
                       ["orders_status_region_idx", "f", "region"]],
}


class FakePsqlMixin:
    """Put a fake psql first on PATH for the duration of a test."""

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        bindir = os.path.join(self.tmp.name, "bin")
        os.mkdir(bindir)
        psql = os.path.join(bindir, "psql")
        with open(psql, "w") as f:
            f.write(FAKE_PSQL.format(python=sys.executable))
        os.chmod(psql, 0o755)
        self.log_path = os.path.join(self.tmp.name, "psql.log")
        self.env = {
            "PATH": bindir + os.pathsep + os.environ.get("PATH", ""),
            "FAKE_PSQL_LOG": self.log_path,
            "FAKE_PSQL_DATA": json.dumps(SHOP),
        }
        patcher = patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        for var in ("PGPASSWORD", "PGDATABASE", "FAKE_PSQL_FAIL"):
            os.environ.pop(var, None)

    def calls(self):
        if not os.path.exists(self.log_path):
            return []
        with open(self.log_path) as f:
            return [json.loads(line) for line in f]

    def run_tool(self, *args, cwd=None, extra_env=None):
        env = dict(os.environ)
        env.update(extra_env or {})
        return subprocess.run(
            [sys.executable, TOOL] + list(args),
            capture_output=True, text=True, timeout=30, cwd=cwd or self.tmp.name,
            env=env, stdin=subprocess.DEVNULL,
        )


def make_args(**overrides):
    args = dict(db=None, db_url=None, schema="public", tables=None, compact=False, output=None)
    args.update(overrides)
    return SimpleNamespace(**args)


class TestVersionAndHelp(unittest.TestCase):
    def run_tool(self, *args):
        return subprocess.run([sys.executable, TOOL] + list(args),
                              capture_output=True, text=True, timeout=30)

    def test_version_constant(self):
        self.assertEqual(dbdocs.VERSION, "0.1.1")

    def test_version_long_and_short(self):
        for flag in ("--version", "-V"):
            r = self.run_tool(flag)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stdout, BANNER)
            self.assertEqual(r.stderr, "")

    def test_help_long_and_short(self):
        for flag in ("--help", "-h"):
            r = self.run_tool(flag)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stderr, "")
            self.assertTrue(r.stdout.startswith(HELP_FIRST_LINE), r.stdout)
            self.assertTrue(r.stdout.endswith(
                "\n\nManual: https://labs.stech-sol.com/tools/dbdocs\n"))
            headings = ["Usage:", "Options:", "Examples:", "Notes:", "Exit status:"]
            positions = [r.stdout.index("\n\n" + h + "\n  ") for h in headings]
            self.assertEqual(positions, sorted(positions))
            self.assertNotIn("dbdocs.py", r.stdout)

    def test_help_lists_every_flag(self):
        r = self.run_tool("--help")
        self.assertEqual(r.returncode, 0)
        for option in ("-d, --db <NAME>", "-o, --output <FILE>", "-c, --compact",
                       "-t, --tables <LIST>", "-s, --schema <NAME>", "    --db-url <URI>",
                       "-h, --help", "-V, --version"):
            self.assertIn("\n  " + option + " ", r.stdout)

    def test_help_shows_the_website_examples(self):
        r = self.run_tool("--help")
        self.assertIn("\n  dbdocs --db mydatabase\n", r.stdout)
        self.assertIn("\n  dbdocs --db mydatabase --output SCHEMA.md --tables users,orders\n",
                      r.stdout)

    def test_unknown_option_is_a_usage_error(self):
        r = self.run_tool("--db", "shop", "--bogus")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")
        self.assertEqual(r.stderr, "dbdocs: unrecognized arguments: --bogus\n" + USAGE_HINT)

    def test_missing_option_value_is_a_usage_error(self):
        r = self.run_tool("--db", "shop", "--tables")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")
        self.assertEqual(r.stderr, "dbdocs: argument --tables/-t: expected one argument\n"
                         + USAGE_HINT)

    def test_no_database_is_a_usage_error(self):
        env = {k: v for k, v in os.environ.items() if k != "PGDATABASE"}
        r = subprocess.run([sys.executable, TOOL], capture_output=True, text=True,
                           timeout=30, env=env)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")
        self.assertTrue(r.stderr.startswith("dbdocs: No database specified"), r.stderr)
        self.assertTrue(r.stderr.endswith(USAGE_HINT), r.stderr)


class TestConnectionParams(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(os.environ, {}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_db_flag(self):
        params = dbdocs.get_connection_params(make_args(db="mydatabase"))
        self.assertEqual(params["db"], "mydatabase")
        self.assertEqual(params["dbname"], "mydatabase")
        self.assertIsNone(params["password"])

    def test_pgdatabase_env_is_the_default(self):
        os.environ["PGDATABASE"] = "envdb"
        self.assertEqual(dbdocs.get_connection_params(make_args())["db"], "envdb")

    def test_db_flag_overrides_env(self):
        os.environ["PGDATABASE"] = "envdb"
        self.assertEqual(dbdocs.get_connection_params(make_args(db="clidb"))["db"], "clidb")

    def test_host_port_user_are_left_to_libpq(self):
        params = dbdocs.get_connection_params(make_args(db="mydb"))
        self.assertEqual(set(params), {"db", "dbname", "password"})

    def test_db_url_password_is_taken_out_of_the_uri(self):
        params = dbdocs.get_connection_params(
            make_args(db_url="postgresql://admin:s%40cret@dbhost:6432/proddb?sslmode=verify-full"))
        self.assertEqual(params["db"], "proddb")
        self.assertEqual(params["password"], "s@cret")
        self.assertEqual(params["dbname"], "postgresql://admin@dbhost:6432/proddb?sslmode=verify-full")

    def test_db_url_postgres_scheme_without_password(self):
        params = dbdocs.get_connection_params(make_args(db_url="postgres://u@h:5432/testdb"))
        self.assertEqual(params["db"], "testdb")
        self.assertIsNone(params["password"])
        self.assertEqual(params["dbname"], "postgres://u@h:5432/testdb")

    def test_split_db_url_keeps_conninfo_strings(self):
        self.assertEqual(dbdocs.split_db_url("host=h dbname=d"), ("host=h dbname=d", None, ""))


class TestRunPsql(FakePsqlMixin, unittest.TestCase):
    def test_no_psql(self):
        with patch.object(dbdocs.shutil, "which", return_value=None), \
                patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit) as ctx:
                dbdocs.run_psql("SELECT 1", {"db": "test", "dbname": "test"})
        self.assertEqual(ctx.exception.code, 1)

    def test_no_db(self):
        with patch("sys.stderr", new_callable=io.StringIO):
            with self.assertRaises(SystemExit) as ctx:
                dbdocs.run_psql("SELECT 1", {"db": "", "dbname": ""})
        self.assertEqual(ctx.exception.code, 1)

    def test_psql_is_called_safely(self):
        params = {"db": "proddb", "dbname": "postgresql://admin@dbhost/proddb", "password": "s3cret"}
        dbdocs.get_tables(params, "public", "users, orders")
        (call,) = self.calls()
        argv = call["argv"]
        self.assertIn("--no-psqlrc", argv)
        self.assertIn("--no-password", argv)
        self.assertIn("--set=ON_ERROR_STOP=1", argv)
        self.assertIn("--dbname=postgresql://admin@dbhost/proddb", argv)
        self.assertNotIn("s3cret", " ".join(argv))
        self.assertEqual(call["pgpassword"], "s3cret")
        # Names travel as psql variables and are quoted by psql, never pasted into SQL.
        self.assertEqual(call["vars"]["schema"], "public")
        self.assertEqual(call["vars"]["tables"], "users,orders")
        self.assertIn(":'schema'", call["sql"])
        self.assertNotIn("users", call["sql"])

    def test_hostile_names_never_reach_the_sql_text(self):
        params = {"db": "d", "dbname": "d"}
        evil = "x'); DROP TABLE users; --"
        dbdocs.get_columns(params, evil, evil)
        dbdocs.get_primary_keys(params, evil, evil)
        dbdocs.get_foreign_keys(params, evil, evil)
        dbdocs.get_indexes(params, evil, evil)
        dbdocs.get_enum_types(params, evil)
        dbdocs.get_tables(params, evil, evil)
        for call in self.calls():
            self.assertNotIn("DROP TABLE", call["sql"])
            self.assertIn(evil, call["vars"].values())

    def test_values_with_pipes_and_newlines_survive(self):
        rows = dbdocs.run_psql("SELECT columns -- format_type", {"db": "d", "dbname": "d"},
                               {"table": "users"})
        self.assertEqual(rows[1], ["email", "character varying(255)", "NO", "",
                                   "Login email\nlower-cased"])
        tables = dbdocs.get_tables({"db": "d", "dbname": "d"}, "public")
        self.assertEqual(tables[0], {"name": "orders", "comment": "Customer orders | one per checkout"})
        self.assertEqual(tables[1], {"name": "users", "comment": None})

    def test_psql_failure_exits_with_its_message(self):
        os.environ["FAKE_PSQL_FAIL"] = 'FATAL:  database "nope" does not exist'
        with patch("sys.stderr", new_callable=io.StringIO) as err:
            with self.assertRaises(SystemExit) as ctx:
                dbdocs.run_psql("SELECT 1", {"db": "nope", "dbname": "nope"})
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn('database "nope" does not exist', err.getvalue())

    def test_psql_failure_without_stderr_still_exits(self):
        os.environ["FAKE_PSQL_FAIL"] = " "
        with patch("sys.stderr", new_callable=io.StringIO) as err:
            with self.assertRaises(SystemExit):
                dbdocs.run_psql("SELECT 1", {"db": "d", "dbname": "d"})
        self.assertIn("psql exited with status 2", err.getvalue())


class TestCatalogueParsing(unittest.TestCase):
    params = {"db": "d", "dbname": "d"}

    def test_primary_keys_keep_key_order(self):
        with patch.object(dbdocs, "run_psql", return_value=[["region"], ["id"]]):
            self.assertEqual(dbdocs.get_primary_keys(self.params, "public", "orders"), ["region", "id"])

    def test_composite_foreign_key_is_one_entry(self):
        rows = [["order_region", "public", "orders", "region", "NO ACTION", "CASCADE", "fk_order"],
                ["order_id", "public", "orders", "id", "NO ACTION", "CASCADE", "fk_order"]]
        with patch.object(dbdocs, "run_psql", return_value=rows):
            (fk,) = dbdocs.get_foreign_keys(self.params, "public", "order_items")
        self.assertEqual(fk["column"], "order_region, order_id")
        self.assertEqual(fk["ref_table"], "orders")
        self.assertEqual(fk["ref_column"], "region, id")
        self.assertEqual(fk["delete_rule"], "CASCADE")
        self.assertEqual(fk["update_rule"], "NO ACTION")

    def test_foreign_key_to_other_schema_is_qualified(self):
        rows = [["user_id", "auth", "users", "id", "NO ACTION", "NO ACTION", "fk"]]
        with patch.object(dbdocs, "run_psql", return_value=rows):
            (fk,) = dbdocs.get_foreign_keys(self.params, "public", "events")
        self.assertEqual(fk["ref_table"], "auth.users")

    def test_indexes_group_columns_and_expressions(self):
        rows = [["idx_a", "f", "status"], ["idx_a", "f", "region"], ["idx_b", "t", "lower(email)"]]
        with patch.object(dbdocs, "run_psql", return_value=rows):
            idx = dbdocs.get_indexes(self.params, "public", "t")
        self.assertEqual(idx, [
            {"name": "idx_a", "unique": False, "columns": ["status", "region"]},
            {"name": "idx_b", "unique": True, "columns": ["lower(email)"]},
        ])

    def test_enum_values_keep_order(self):
        rows = [["mood", "happy"], ["mood", "sad"], ["size", "s"]]
        with patch.object(dbdocs, "run_psql", return_value=rows):
            enums = dbdocs.get_enum_types(self.params, "public")
        self.assertEqual(enums, [{"name": "mood", "values": ["happy", "sad"]},
                                 {"name": "size", "values": ["s"]}])

    def test_markdown_cell_escaping(self):
        self.assertEqual(dbdocs.md_cell("'a|b'::text"), "'a\\|b'::text")
        self.assertEqual(dbdocs.md_cell("line one\nline two"), "line one line two")
        self.assertEqual(dbdocs.md_code("a`b"), "`` a`b ``")


class TestGenerateMarkdown(FakePsqlMixin, unittest.TestCase):
    params = {"db": "shop", "dbname": "shop", "password": None}

    def generate(self, **overrides):
        with patch("sys.stdout", new_callable=io.StringIO) as out, \
                patch("sys.stderr", new_callable=io.StringIO) as err:
            dbdocs.generate_markdown(self.params, make_args(**overrides))
        return out.getvalue(), err.getvalue()

    def test_full_document(self):
        out, _ = self.generate()
        self.assertIn("# shop Schema", out)
        self.assertIn("## Enum Types", out)
        self.assertIn("### order_status", out)
        self.assertIn("- `pending`\n- `paid`\n- `shipped`", out)
        self.assertIn("## orders", out)
        self.assertIn("*Customer orders | one per checkout*", out)
        self.assertIn("| Column | Type | Nullable | Default | Description |", out)
        self.assertIn("| id | uuid | NO | gen_random_uuid() | Primary key |", out)
        self.assertIn("| email | character varying(255) | NO |  | Login email lower-cased |", out)
        self.assertIn("| note | text | YES | 'a\\|b'::text |  |", out)
        self.assertIn("**Primary Key:** region, id", out)
        self.assertIn("**Foreign Key:** user_id -> users(id) [CASCADE/NO ACTION]", out)
        self.assertIn("**Indexes:** orders_status_region_idx on (status, region)", out)
        self.assertIn("**Indexes:** users_email_key (UNIQUE) on (lower((email)::text))", out)
        self.assertLess(out.index("## orders"), out.index("## users"))

    def test_schema_is_passed_through(self):
        self.generate(schema="audit")
        self.assertTrue(all(c["vars"]["schema"] == "audit" for c in self.calls()))

    def test_tables_filter_and_missing_table_warning(self):
        _, err = self.generate(tables="orders,users,ghost")
        table_calls = [c for c in self.calls() if "relkind" in c["sql"]]
        self.assertEqual(table_calls[0]["vars"]["tables"], "orders,users,ghost")
        self.assertIn("table not found in schema public: ghost", err)

    def test_compact_drops_only_empty_table_columns(self):
        out, _ = self.generate(compact=True)
        orders = out[out.index("## orders"):out.index("## users")]
        users = out[out.index("## users"):]
        # orders: some defaults, no descriptions -> Description column dropped
        self.assertIn("| Column | Type | Nullable | Default |\n", orders)
        self.assertIn("| region | text | NO |  |", orders)
        # every database column is still documented
        for name in ("region", "id", "user_id", "status", "note"):
            self.assertIn("| %s |" % name, orders)
        # users has both defaults and descriptions -> full table
        self.assertIn("| Column | Type | Nullable | Default | Description |", users)

    def test_output_file(self):
        target = os.path.join(self.tmp.name, "SCHEMA.md")
        out, _ = self.generate(output=target)
        self.assertIn("Written to %s" % target, out)
        with open(target, encoding="utf-8") as f:
            content = f.read()
        self.assertTrue(content.startswith("# shop Schema\n"))
        self.assertIn("## users", content)


class TestCommandLine(FakePsqlMixin, unittest.TestCase):
    """The usage examples from the website, run end to end against the fake psql."""

    def test_db_to_stdout(self):
        r = self.run_tool("--db", "mydatabase")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("# mydatabase Schema", r.stdout)
        self.assertIn("## users", r.stdout)
        self.assertIn("--dbname=mydatabase", self.calls()[0]["argv"])

    def test_unwritable_output_is_an_error_not_a_traceback(self):
        r = self.run_tool("--db", "mydatabase", "--output", self.tmp.name)
        self.assertEqual(r.returncode, 1)
        self.assertIn("dbdocs: cannot write %s:" % self.tmp.name, r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_output_and_tables(self):
        r = self.run_tool("--db", "mydatabase", "--output", "SCHEMA.md", "--tables", "users,orders")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Written to SCHEMA.md", r.stdout)
        with open(os.path.join(self.tmp.name, "SCHEMA.md"), encoding="utf-8") as f:
            self.assertIn("## orders", f.read())

    def test_short_flags(self):
        r = self.run_tool("-d", "mydatabase", "-s", "public", "-t", "users", "-c", "-o", "out.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "out.md")))

    def test_db_url_password_goes_to_env_not_argv(self):
        r = self.run_tool("--db-url", "postgresql://app:pa%3Ass@db.internal:5432/shop?sslmode=require")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("# shop Schema", r.stdout)
        for call in self.calls():
            self.assertNotIn("pa:ss", " ".join(call["argv"]))
            self.assertNotIn("pa%3Ass", " ".join(call["argv"]))
            self.assertEqual(call["pgpassword"], "pa:ss")
            self.assertIn("--dbname=postgresql://app@db.internal:5432/shop?sslmode=require", call["argv"])

    def test_connection_error_is_reported(self):
        r = self.run_tool("--db", "mydatabase", extra_env={
            "FAKE_PSQL_FAIL": "psql: error: connection to server failed: Connection refused"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("Connection refused", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_runs_through_a_symlink_from_another_directory(self):
        if not os.access(TOOL, os.X_OK):
            self.skipTest("dbdocs.py is not executable (chmod +x dbdocs.py)")
        workdir = os.path.join(self.tmp.name, "work")
        os.mkdir(workdir)
        for name in ("dbdocs", "schema-docs"):
            os.symlink(TOOL, os.path.join(self.tmp.name, "bin", name))
            r = subprocess.run([name, "--version"], capture_output=True, text=True,
                               timeout=30, cwd=workdir, env=dict(os.environ))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, BANNER)
            # The program name is always dbdocs, whatever the link is called.
            r = subprocess.run([name, "--help"], capture_output=True, text=True,
                               timeout=30, cwd=workdir, env=dict(os.environ))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(r.stdout.startswith(HELP_FIRST_LINE))
            r = subprocess.run([name, "-z"], capture_output=True, text=True,
                               timeout=30, cwd=workdir, env=dict(os.environ))
            self.assertEqual(r.returncode, 2)
            self.assertEqual(r.stderr, "dbdocs: unrecognized arguments: -z\n" + USAGE_HINT)


if __name__ == "__main__":
    unittest.main()
