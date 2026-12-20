"""Create a private, verified PostgreSQL backup and restore to a NEW drill database."""
import argparse, hashlib, json, os, re, shutil, subprocess, tempfile
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import inspect, MetaData, Table, select
from database.connection import postgres_engine, begin_snapshot
from database.migrate_postgres import TABLES

REQUIRED=set(TABLES)|{'fitness_schema','auth_owner','auth_sessions'}
ALLOWED=REQUIRED|{'model_usage'}
def hashfile(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
    return h.hexdigest()
def fingerprint(c):
    inspector=inspect(c)
    if set(inspector.get_schema_names())-{'public','information_schema','pg_catalog'}:
        raise ValueError('Use a dedicated database without additional user schemas.')
    names=set(inspector.get_table_names(schema='public'))
    if not REQUIRED<=names or not names<=ALLOWED:
        raise ValueError('Use an initialized dedicated owner database, not a shared database.')
    meta=MetaData(); result={}
    for name in sorted(names):
        t=Table(name,meta,schema='public',autoload_with=c)
        pk=list(t.primary_key.columns)
        if not pk: raise ValueError('Unexpected table without primary key.')
        h=hashlib.sha256(); count=0
        for row in c.execute(select(t).order_by(*pk)).mappings():
            h.update(json.dumps(dict(row),sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode());h.update(b'\n');count+=1
        result[name]={'rows':count,'sha256':h.hexdigest()}
    return result
def identity(c):
    return list(c.exec_driver_sql("SELECT current_database(),inet_server_addr()::text,inet_server_port()").one())
def cli_env(url):
    # Do not include credentials in argv; only the child process gets them.
    env={k:v for k,v in os.environ.items() if not k.startswith('PG')}
    env.update(PGHOST=url.host,PGPORT=str(url.port or 5432),PGDATABASE=url.database,PGUSER=url.username or '',PGPASSWORD=url.password or '',PGCONNECT_TIMEOUT='10')
    for key in ('sslmode','sslrootcert','channel_binding'):
        if key in url.query: env['PG'+key.upper()]=str(url.query[key])
    return env
def tool(name):
    base=os.getenv('FITNESS_PG_BIN','')
    if base:
        p=Path(base)/(name+('.exe' if os.name=='nt' else ''))
        if p.is_file(): return str(p.resolve())
    p=shutil.which(name)
    if not p: raise ValueError('PostgreSQL command-line tools missing. Set FITNESS_PG_BIN to PostgreSQL bin directory.')
    return p
def run(name,args,url):
    # Errors may contain connection details; never print raw stderr.
    result=subprocess.run([tool(name),*args],env=cli_env(url),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=600)
    if result.returncode: raise RuntimeError(f'{name} failed. Check PostgreSQL tool version, connection and role permissions.')
def create(engine,output):
    output=Path(output).resolve(); output.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    final=output/('fitness-'+stamp); temp=Path(tempfile.mkdtemp(prefix='.fitness-backup-',dir=output))
    try:
        archive=temp/'fitness.dump'
        with engine.connect() as c:
            begin_snapshot(c)
            snapshot=c.exec_driver_sql('SELECT pg_export_snapshot()').scalar_one()
            source=identity(c); hashes=fingerprint(c)
            run('pg_dump',['--format=custom','--no-owner','--no-acl','--no-password','--snapshot='+snapshot,'--file='+str(archive)],engine.url)
        manifest={'format':'fitness-pg-backup-v1','created_utc':stamp,'source':source,'sha256':hashfile(archive),'tables':hashes}
        (temp/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
        if final.exists(): raise ValueError('Backup destination already exists.')
        temp.rename(final)
        return final
    finally:
        if temp.exists(): shutil.rmtree(temp)
def restore(engine,folder):
    folder=Path(folder).resolve(); archive=folder/'fitness.dump'
    manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('format')!='fitness-pg-backup-v1' or hashfile(archive)!=manifest.get('sha256'):
        raise ValueError('Backup checksum mismatch. No restore attempted.')
    if not re.fullmatch(r'fitness_restore_[A-Za-z0-9_]{1,45}',engine.url.database): raise ValueError('Restore only into a new database named fitness_restore_...')
    with engine.connect() as c:
        target=identity(c)
        if target==manifest.get('source') or target[0]==manifest.get('source',[None])[0]: raise ValueError('Refusing to restore over the source database.')
        if inspect(c).get_table_names(schema='public') or inspect(c).get_view_names(schema='public') or inspect(c).get_sequence_names(schema='public'):
            raise ValueError('Restore target is not empty. Use a new drill database.')
    run('pg_restore',['--dbname='+engine.url.database,'--no-password','--single-transaction','--exit-on-error','--no-owner','--no-privileges',str(archive)],engine.url)
    with engine.begin() as c:
        begin_snapshot(c)
        if fingerprint(c)!=manifest['tables']: raise RuntimeError('Restored table fingerprints differ. Do not use this drill database.')
    # A restored snapshot must not resurrect old authenticated sessions.
    with engine.begin() as c: revoked=c.exec_driver_sql('DELETE FROM auth_sessions').rowcount
    return {'verified':True,'tables':len(manifest['tables']),'revoked_sessions':revoked}
def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='cmd',required=True)
    b=sub.add_parser('backup'); b.add_argument('--output',default='backups')
    r=sub.add_parser('restore-drill');r.add_argument('--backup',required=True)
    args=p.parse_args()
    try:
        name='FITNESS_DATABASE_URL' if args.cmd=='backup' else 'FITNESS_RESTORE_DATABASE_URL'
        e=postgres_engine(os.getenv(name,''))
        try:
            if args.cmd=='backup': print('Backup complete:',create(e,args.output))
            else: print(json.dumps(restore(e,args.backup),indent=2))
        finally: e.dispose()
    except (ValueError,RuntimeError) as err: raise SystemExit(str(err)) from None
    except Exception: raise SystemExit('Backup/restore could not be verified. Check configuration and files; source database was not modified.') from None
if __name__=='__main__': main()
