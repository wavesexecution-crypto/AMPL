"""Storage: PostgreSQL on a server, SQLite for the local demo. Same SQL for both."""
import os, sqlite3, threading
from contextlib import contextmanager

TABLES = """
CREATE TABLE entity(id {pk}, name TEXT NOT NULL, layer TEXT NOT NULL, closed_through TEXT NOT NULL DEFAULT '1900-01-01');
CREATE TABLE branch(id {pk}, entity_id INTEGER NOT NULL REFERENCES entity(id), name TEXT NOT NULL);
CREATE TABLE users(id {pk}, login TEXT UNIQUE NOT NULL, name TEXT NOT NULL, pw TEXT NOT NULL, role TEXT NOT NULL, entity_id INTEGER NOT NULL REFERENCES entity(id), branch_id INTEGER REFERENCES branch(id), limit_paise BIGINT NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1, fails INTEGER NOT NULL DEFAULT 0, locked_until TEXT);
CREATE TABLE sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires TEXT NOT NULL);
CREATE TABLE party(id {pk}, entity_id INTEGER NOT NULL REFERENCES entity(id), kind TEXT NOT NULL, name TEXT NOT NULL, phone TEXT, email TEXT, address TEXT, id_type TEXT, id_masked TEXT, id_hash TEXT, mse INTEGER NOT NULL DEFAULT 0, UNIQUE(entity_id, id_hash));
CREATE TABLE product(id {pk}, entity_id INTEGER NOT NULL REFERENCES entity(id), code TEXT NOT NULL, version INTEGER NOT NULL, name TEXT NOT NULL, status TEXT NOT NULL, spec TEXT NOT NULL, UNIQUE(entity_id, code, version));
CREATE TABLE loan(id {pk}, entity_id INTEGER NOT NULL REFERENCES entity(id), branch_id INTEGER NOT NULL REFERENCES branch(id), number TEXT UNIQUE NOT NULL, party_id INTEGER NOT NULL REFERENCES party(id), co_party_id INTEGER REFERENCES party(id), product_id INTEGER NOT NULL REFERENCES product(id), status TEXT NOT NULL, terms TEXT NOT NULL, amount BIGINT NOT NULL, limit_paise BIGINT NOT NULL, purpose TEXT, collector_id INTEGER REFERENCES users(id), stage TEXT NOT NULL DEFAULT 'NORMAL');
CREATE TABLE event(id {pk}, loan_id INTEGER NOT NULL REFERENCES loan(id), kind TEXT NOT NULL, value_date TEXT NOT NULL, booked_at TEXT NOT NULL, user_id INTEGER NOT NULL REFERENCES users(id), amount BIGINT NOT NULL CHECK (amount >= 0), tax BIGINT NOT NULL DEFAULT 0, mode TEXT, rate TEXT, n INTEGER NOT NULL DEFAULT 0, io INTEGER NOT NULL DEFAULT 0, ref TEXT, channel TEXT, note TEXT, lat TEXT, lon TEXT, reverses INTEGER UNIQUE REFERENCES event(id), idem TEXT UNIQUE NOT NULL);
CREATE TABLE collateral(id {pk}, loan_id INTEGER NOT NULL REFERENCES loan(id), kind TEXT NOT NULL, description TEXT NOT NULL, value BIGINT NOT NULL, valued_on TEXT NOT NULL, released_on TEXT);
CREATE TABLE approval(id {pk}, entity_id INTEGER NOT NULL REFERENCES entity(id), action TEXT NOT NULL, loan_id INTEGER REFERENCES loan(id), title TEXT NOT NULL, payload TEXT NOT NULL, amount BIGINT NOT NULL DEFAULT 0, maker INTEGER NOT NULL REFERENCES users(id), at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING', checker INTEGER REFERENCES users(id), decided_at TEXT, reason TEXT, CHECK (checker IS NULL OR checker <> maker));
CREATE TABLE audit(id INTEGER PRIMARY KEY, entity_id INTEGER, user_id INTEGER, at TEXT NOT NULL, action TEXT NOT NULL, subject TEXT NOT NULL, detail TEXT NOT NULL, prev TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TABLE caselog(id {pk}, loan_id INTEGER NOT NULL REFERENCES loan(id), user_id INTEGER NOT NULL REFERENCES users(id), at TEXT NOT NULL, kind TEXT NOT NULL, note TEXT NOT NULL, ptp_amount BIGINT, ptp_date TEXT);
CREATE TABLE document(id {pk}, entity_id INTEGER NOT NULL REFERENCES entity(id), loan_id INTEGER REFERENCES loan(id), kind TEXT NOT NULL, name TEXT NOT NULL, mime TEXT NOT NULL, sha TEXT NOT NULL, size INTEGER NOT NULL, content {blob} NOT NULL);
CREATE TABLE bankline(id {pk}, entity_id INTEGER NOT NULL REFERENCES entity(id), day TEXT NOT NULL, amount BIGINT NOT NULL, ref TEXT NOT NULL, event_id INTEGER UNIQUE REFERENCES event(id), UNIQUE(entity_id, ref));
CREATE TABLE mandate(id {pk}, loan_id INTEGER NOT NULL REFERENCES loan(id), umrn TEXT NOT NULL, max_paise BIGINT NOT NULL, status TEXT NOT NULL);
CREATE TABLE template(id {pk}, entity_id INTEGER NOT NULL REFERENCES entity(id), code TEXT NOT NULL, body TEXT NOT NULL, UNIQUE(entity_id, code));
CREATE TABLE outbox(id {pk}, entity_id INTEGER NOT NULL REFERENCES entity(id), loan_id INTEGER REFERENCES loan(id), code TEXT NOT NULL, day TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'QUEUED', UNIQUE(loan_id, code, day));
CREATE INDEX event_loan ON event(loan_id);
"""
LOCKED = ("event", "audit", "caselog", "document")      # append-only


class DB:
    def __init__(self, url):
        self.pg = url.startswith("postgres")
        self.url, self.local = url, threading.local()
        self.lock = threading.RLock()

    def conn(self):
        c = getattr(self.local, "c", None)
        if self.pg and c is not None and c.closed:
            c = None
        if c is None:
            if self.pg:
                import psycopg
                from psycopg.rows import dict_row
                c = psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5)
            else:
                c = sqlite3.connect(self.url, isolation_level=None, timeout=20)
                c.row_factory = sqlite3.Row
                c.execute("PRAGMA foreign_keys=ON")
                c.execute("PRAGMA journal_mode=WAL")
            self.local.c, self.local.depth = c, 0
        return c

    @contextmanager
    def tx(self):
        c = self.conn()
        if self.local.depth:
            yield
            return
        self.local.depth = 1
        try:
            begin = "SELECT pg_advisory_xact_lock(4242)" if self.pg else "BEGIN IMMEDIATE"
            try:
                c.execute(begin)
            except Exception:
                if not (self.pg and c.closed):
                    raise
                c = self.conn()               # PostgreSQL restarted: reconnect once
                self.local.depth = 1
                c.execute(begin)
            yield
            c.commit()
        except BaseException:
            if not (self.pg and c.closed):
                c.rollback()
            raise
        finally:
            self.local.depth = 0

    def q(self, sql, *a):
        c = self.conn()
        try:
            cur = c.execute(sql.replace("?", "%s") if self.pg else sql, a)
        except Exception:
            if not self.pg or self.local.depth:
                raise
            if not c.closed:
                c.rollback()
                raise
            c = self.conn()                   # PostgreSQL restarted: reconnect once
            cur = c.execute(sql.replace("?", "%s"), a)
        rows = [dict(r) for r in cur.fetchall()] if cur.description else []
        if self.pg and not self.local.depth:
            c.commit()
        return rows

    def one(self, sql, *a):
        r = self.q(sql, *a)
        return r[0] if r else None

    def add(self, table, **v):
        k = list(v)
        return self.q(f"INSERT INTO {table}({','.join(k)}) VALUES ({','.join('?' * len(k))}) RETURNING id", *v.values())[0]["id"]

    def setup(self):
        with self.tx():
            have = self.one("SELECT 1 AS x FROM information_schema.tables WHERE table_name='entity' AND table_schema=current_schema()") if self.pg \
                else self.one("SELECT 1 AS x FROM sqlite_master WHERE name='entity'")
            if have:
                return False
            sql = TABLES.format(pk="INTEGER PRIMARY KEY GENERATED ALWAYS AS IDENTITY" if self.pg else "INTEGER PRIMARY KEY AUTOINCREMENT", blob="BYTEA" if self.pg else "BLOB")
            for s in sql.strip().split(";\n"):
                if s.strip(" ;\n"):
                    self.conn().execute(s.rstrip(";\n"))
            if self.pg:
                self.conn().execute("CREATE FUNCTION deny() RETURNS trigger LANGUAGE plpgsql AS $$BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END$$")
            for t in LOCKED:
                if self.pg:
                    self.conn().execute(f"CREATE TRIGGER no_change BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION deny()")
                else:
                    for op in ("UPDATE", "DELETE"):
                        self.conn().execute(f"CREATE TRIGGER {t}_{op} BEFORE {op} ON {t} BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END")
            return True


def connect():
    return DB(os.environ.get("LMS_DATABASE_URL") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "lms-demo.sqlite3"))
