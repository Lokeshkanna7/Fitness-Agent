"""Add shared cloud usage ledger and import prior local attempts idempotently."""
import argparse, os, sqlite3
from contextlib import closing
from pathlib import Path
from sqlalchemy import inspect
from database.connection import postgres_engine,begin_write

def upgrade(engine,legacy=None):
    rows=[]
    if legacy is not None:
        p=Path(legacy).resolve()
        if not p.is_file(): raise ValueError('Legacy usage file not found.')
        with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as db:
            rows=db.execute('SELECT id,day,provider,status,input_tokens,output_tokens,estimate FROM usage').fetchall()
    with engine.begin() as c:
        begin_write(c)
        if c.exec_driver_sql('SELECT version FROM fitness_schema').scalar_one()!=2: raise ValueError('Expected the Phase 9B PostgreSQL database.')
        if not {'auth_owner','auth_sessions'}<=set(inspect(c).get_table_names()): raise ValueError('Provision the Phase 9B owner account first.')
        c.exec_driver_sql('''CREATE TABLE IF NOT EXISTS model_usage (
            id TEXT PRIMARY KEY, day TEXT NOT NULL, provider TEXT NOT NULL, status TEXT NOT NULL,
            input_tokens BIGINT, output_tokens BIGINT, estimate DOUBLE PRECISION)''')
        c.exec_driver_sql('CREATE INDEX IF NOT EXISTS ix_model_usage_day ON model_usage(day)')
        for row in rows:
            c.exec_driver_sql('INSERT INTO model_usage VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING',tuple(row))
            old=c.exec_driver_sql('SELECT id,day,provider,status,input_tokens,output_tokens,estimate FROM model_usage WHERE id=%s',(row[0],)).one()
            if tuple(old)!=tuple(row): raise ValueError('Legacy usage row conflicts with database. Upgrade rolled back.')
    return len(rows)
def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--legacy-usage');args=p.parse_args()
    try:
        e=postgres_engine(os.getenv('FITNESS_DATABASE_URL',''))
        try: n=upgrade(e,args.legacy_usage)
        finally: e.dispose()
        print(f'Phase 9C PostgreSQL upgrade verified. Legacy usage rows checked: {n}.')
    except (ValueError,RuntimeError) as err: raise SystemExit(str(err)) from None
    except Exception: raise SystemExit('Upgrade failed; verify database URL and owner setup.') from None
if __name__=='__main__': main()
