"""Initialize only a new, empty, dedicated staging database with no personal records."""
import argparse,getpass,os,tempfile
from pathlib import Path
from sqlalchemy import inspect
from database.connection import initialize,postgres_engine
from database.migrate_postgres import migrate
from database.phase9c_upgrade import upgrade
from api.owner import provision

def init(engine, username, password):
    if engine.url.database!='fitness_staging':
        raise ValueError('Use a fresh database named fitness_staging.')
    if len(password)<12 or len(password)>256: raise ValueError('Use a password of 12–256 characters.')
    import re
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}',username): raise ValueError('Invalid username.')
    with engine.connect() as c:
        i=inspect(c)
        if i.get_table_names(schema='public') or i.get_view_names(schema='public') or i.get_sequence_names(schema='public'):
            raise ValueError('Staging database is not empty. No changes made.')
    with tempfile.TemporaryDirectory() as d:
        src=initialize(Path(d)/'blank.db')
        migrate(src,engine)
    provision(engine,username,password)
    upgrade(engine)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--username',required=True);args=p.parse_args()
    password=getpass.getpass('New staging owner password (12+ characters): ')
    if password!=getpass.getpass('Confirm staging password: '): raise SystemExit('Passwords do not match.')
    e=None
    try:
        url=os.environ.get('FITNESS_STAGING_DATABASE_URL','')
        e=postgres_engine(url,deployment='production')
        if e.url.host in ('localhost','127.0.0.1','::1') or '-pooler.' in e.url.host:
            raise ValueError('Use a remote direct staging connection, not local or pooled.')
        init(e,args.username,password)
        print('Staging owner configured; no fitness records copied.')
    except ValueError as err: raise SystemExit(str(err)) from None
    except Exception: raise SystemExit('Staging initialization failed. Verify credentials/TLS; a partial staging schema may remain. Use a new EMPTY staging database for retry.') from None
    finally:
        if e is not None: e.dispose()
if __name__=='__main__': main()
