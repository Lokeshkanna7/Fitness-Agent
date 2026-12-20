"""Read-only SQLite v2 -> empty LOCAL PostgreSQL database, atomic verification."""
import argparse, json, os, re, sqlite3
from pathlib import Path
from contextlib import closing
from sqlalchemy import inspect, Table, MetaData, select
from database.connection import postgres_engine

TABLES=('users','profiles','goals','nutrition_targets','food_catalog','conversation_sessions',
        'pending_actions','meals','food_entries','weight_entries','exercises','workout_plans',
        'planned_exercises','workout_sessions','workout_sets','activity_entries','messages','agent_logs')

def schema(c):
    # The checked-in v2 schema is authoritative; PostgreSQL doubles preserve
    # SQLite REAL values and generated rowids preserve ordered history.
    base=Path(__file__).parent
    for file in ('schema.sql','migration_2.sql'):
        for stmt in (base/file).read_text().split(';'):
            stmt=stmt.strip()
            if not stmt or stmt.startswith('PRAGMA') or stmt in ('BEGIN','BEGIN IMMEDIATE','COMMIT'):
                continue
            stmt=re.sub(r'\bREAL\b','DOUBLE PRECISION',stmt)
            stmt=re.sub(r'^(CREATE TABLE \w+\()',r'\1rowid BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,',stmt)
            c.exec_driver_sql(stmt)
    c.exec_driver_sql('CREATE TABLE fitness_schema(version INTEGER PRIMARY KEY CHECK(version=2))')
    c.exec_driver_sql('INSERT INTO fitness_schema VALUES (2)')

def migrate(source, engine):
    source=Path(source).resolve()
    if not source.is_file(): raise ValueError('Use an existing SQLite backup file.')
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src:
        src.row_factory=sqlite3.Row
        src.execute('BEGIN')
        if src.execute('PRAGMA user_version').fetchone()[0]!=2: raise ValueError('SQLite source must be schema v2.')
        if src.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or src.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('SQLite backup failed integrity checks.')
        names={r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if names!=set(TABLES): raise ValueError('SQLite source tables do not match Phase 9A schema; use a Phase 9A backup.')
        if src.execute('SELECT count(*) FROM users').fetchone()[0]>1: raise ValueError('Only single-owner databases are supported.')
        with engine.begin() as c:
            c.exec_driver_sql('SELECT pg_advisory_xact_lock(812930528)')
            if inspect(c).get_table_names() or inspect(c).get_view_names(): raise ValueError('Target PostgreSQL schema must be empty; create a new database.')
            schema(c)
            meta=MetaData()
            counts={}
            for name in TABLES:
                target=Table(name,meta,autoload_with=c)
                rows=[dict(r) for r in src.execute(f'SELECT * FROM {name} ORDER BY rowid')]
                if rows: c.execute(target.insert(),rows)
                columns=[col for col in target.c if col.name!='rowid']
                copied=[dict(row) for row in c.execute(select(*columns).order_by(target.c.rowid)).mappings()]
                if copied!=rows: raise RuntimeError(f'Migration verification failed for {name}; rolled back.')
                counts[name]=len(rows)
            return counts

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',required=True,help='Existing SQLite v2 backup (read only)')
    args=parser.parse_args()
    try:
        engine=postgres_engine(os.environ.get('FITNESS_DATABASE_URL',''))
        try: counts=migrate(args.source,engine)
        finally: engine.dispose()
    except (ValueError,RuntimeError) as e:
        raise SystemExit(str(e)) from None
    except Exception:
        raise SystemExit('Migration failed and rolled back. Check the local database URL, role permissions and empty target.') from None
    print(json.dumps({'verified':True,'tables':counts,'total_rows':sum(counts.values())},indent=2))
if __name__=='__main__': main()
