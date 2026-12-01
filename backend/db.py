import os
import sqlite3
from pathlib import Path
from contextlib import contextmanager
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / '.env')
DB_PATH = Path(os.getenv('INDIA_DB', str(ROOT / 'data' / 'india.sqlite3')))


def uses_postgres():
    return bool(os.getenv('DATABASE_URL')) and not os.getenv('INDIA_DB')


class PostgresConnection:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, statement, parameters=()):
        return self.connection.execute(statement.replace('?', '%s'), parameters or None)

    def begin_write(self):
        self.connection.execute('LOCK TABLE tours, bookings IN SHARE ROW EXCLUSIVE MODE')


def begin_write(connection):
    if isinstance(connection, PostgresConnection):
        connection.begin_write()
    else:
        connection.execute('BEGIN IMMEDIATE')

@contextmanager
def db():
    if uses_postgres():
        import psycopg
        from psycopg.rows import dict_row
        with psycopg.connect(os.environ['DATABASE_URL'], row_factory=dict_row, connect_timeout=15) as connection:
            yield PostgresConnection(connection)
        return
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    conn.execute('PRAGMA journal_mode=WAL')
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def migrate():
    with db() as c:
        filename = '001_postgres.sql' if uses_postgres() else '001_initial.sql'
        script = (ROOT / 'backend' / 'migrations' / filename).read_text(encoding='utf-8')
        if uses_postgres():
            c.connection.execute('SELECT pg_advisory_xact_lock(271828182)')
            c.connection.execute(script, prepare=False)
        else:
            c.executescript(script)
