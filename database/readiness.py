"""Local preflight: verify database/schema, owner and shared quota without printing secrets."""
import json,os
from pathlib import Path
from sqlalchemy import select
from database.connection import configured_engine
from database.repositories import Repository
from api.deployment import profile,secure_settings

def check():
    deployment=profile(); mode=os.getenv('FITNESS_AUTH_MODE','local')
    secure_settings(deployment,mode)
    if mode!='owner' or not os.getenv('FITNESS_DATABASE_URL'): raise ValueError('Set owner mode and your PostgreSQL database URL.')
    engine=configured_engine(Path('data/fitness.db'))
    try:
        r=Repository(engine)
        if not {'auth_owner','auth_sessions','model_usage'}<=set(r.meta.tables): raise ValueError('Run the Phase 9C upgrade and provision the owner first.')
        with engine.connect() as c:
            users=c.execute(select(r.table('users').c.id)).scalars().all()
            account=c.execute(select(r.table('auth_owner').c.user_id)).scalars().all()
            if len(users)!=1 or account!=users: raise ValueError('Single owner account is not configured.')
        return {'ready':True,'deployment':deployment,'database':'PostgreSQL','owner_configured':True,'shared_usage_ledger':True,'external_ai_enabled':os.getenv('FITNESS_ENABLE_CLOUD_MODELS')=='1'}
    finally: engine.dispose()
if __name__=='__main__':
    try: print(json.dumps(check(),indent=2))
    except (ValueError,RuntimeError) as e: raise SystemExit(str(e)) from None
    except Exception: raise SystemExit('Readiness check failed; verify PostgreSQL and configuration.') from None
