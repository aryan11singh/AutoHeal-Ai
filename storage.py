"""Small transactional database boundary: SQLite default, optional PostgreSQL."""
from contextlib import contextmanager
import sqlite3

SCHEMA = '''CREATE TABLE IF NOT EXISTS incidents (id {id_type}, created TEXT, status TEXT, title TEXT, recommendation TEXT, mode TEXT, sample TEXT, score DOUBLE PRECISION, recovery TEXT);
CREATE TABLE IF NOT EXISTS audit (id {id_type}, time TEXT, incident_id BIGINT, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS samples (id {id_type}, time TEXT, mode TEXT, payload TEXT, anomaly INTEGER);
CREATE TABLE IF NOT EXISTS lab_states (incident_id BIGINT PRIMARY KEY, scenario TEXT NOT NULL, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS log_batches (id {id_type}, received TEXT, summary TEXT);
CREATE TABLE IF NOT EXISTS ingestion_keys (request_key TEXT PRIMARY KEY, digest TEXT NOT NULL, batch_id BIGINT);
CREATE TABLE IF NOT EXISTS process_events (id {id_type}, time TEXT, action TEXT, payload TEXT);'''

class Store:
    def __init__(self,path,postgres_url=None):
        if postgres_url and not postgres_url.startswith(('postgresql://','postgres://')): raise ValueError('Database URL must use PostgreSQL.')
        self.path=path; self.url=postgres_url
        if postgres_url:
            try: import psycopg
            except ImportError as e: raise RuntimeError('Install requirements-postgres.txt for PostgreSQL.') from e
    @contextmanager
    def connect(self):
        if self.url:
            import psycopg
            from psycopg.rows import dict_row
            conn=psycopg.connect(self.url,row_factory=dict_row,connect_timeout=5)
        else:
            conn=sqlite3.connect(self.path,timeout=10); conn.row_factory=sqlite3.Row
        try:
            with conn: yield Session(conn,bool(self.url))
        finally: conn.close()
    def initialize(self):
        with self.connect() as db:
            for query in SCHEMA.format(id_type='BIGSERIAL PRIMARY KEY' if self.url else 'INTEGER PRIMARY KEY').split(';'):
                if query.strip(): db.execute(query)

class Session:
    def __init__(self,conn,postgres): self.conn=conn; self.postgres=postgres
    def execute(self,sql,params=()):
        # All statements are developer-authored; user values are bound separately.
        return self.conn.execute(sql.replace('?','%s') if self.postgres else sql,params)
    def insert(self,sql,params):
        if self.postgres: return self.execute(sql+' RETURNING id',params).fetchone()['id']
        return self.execute(sql,params).lastrowid
    def lock_incident(self,ident):
        if not self.postgres: self.execute('BEGIN IMMEDIATE')
        return self.execute('SELECT * FROM incidents WHERE id=?'+(' FOR UPDATE' if self.postgres else ''),(ident,)).fetchone()
