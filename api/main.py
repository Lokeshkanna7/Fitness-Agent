"""Local-only versioned API for the replacement website. Not a public cloud server."""
from database.connection import begin_snapshot
import json,os,secrets,threading,time
from pathlib import Path
from typing import Annotated
from fastapi import FastAPI, APIRouter, Depends, HTTPException, Query as Param, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials,HTTPBearer
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError,NoResultFound,OperationalError
from database.connection import configured_engine
from database.repositories import Repository,now
from calculations.profile_service import ProfileService
from calculations.engine import estimate
from nutrition.service import NutritionService
from nutrition import usda
from fitness.service import FitnessService,day_value
from progress.service import ProgressService
from agent.memory import Memory
from agent.tools import Tools
from agent.assistant import Agent
from agent.provider import OllamaProvider, RuleOnlyProvider
from agent.cloud import CloudProvider, CloudError, Ledger, PostgresLedger, settings
from agent.food_resolver import FoodResolver
from . import schemas as S
from .owner import OwnerAuth, LoginError, LoginLocked, AccountUnavailable
from .deployment import profile as deployment_profile, secure_settings, RequestGuard

def create_app(repo=None,token=None,provider_factory=OllamaProvider,testing=False,usage_path=None,cloud_transport=None,auth_mode=None,deployment=None):
    deployment=deployment_profile(deployment or ('local' if testing else None))
    app=FastAPI(title='AI Fitness Agent API',version='0.10.0',description='Private single-owner API.',docs_url=None if deployment=='production' else '/docs',redoc_url=None if deployment=='production' else '/redoc',openapi_url=None if deployment=='production' else '/openapi.json')
    mode=auth_mode or ('local' if testing else os.getenv('FITNESS_AUTH_MODE','local'))
    if mode not in ('local','owner'): raise RuntimeError('FITNESS_AUTH_MODE must be local or owner.')
    security=secure_settings(deployment,mode)
    app.state.repo=repo
    ledger=Ledger(usage_path or Path(__file__).resolve().parents[1]/'data'/'model_usage.db')
    lock=threading.RLock(); cache={}; chat_lock=threading.Lock()
    if not security:
        app.add_middleware(CORSMiddleware,allow_origins=['http://localhost:3000','http://127.0.0.1:3000'],allow_methods=['GET','POST','PUT','PATCH','DELETE'],allow_headers=['Authorization','Content-Type'],allow_credentials=False)
    app.add_middleware(RequestGuard,settings=security)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=[security['host']] if security else ['127.0.0.1','localhost','[::1]']+(['testserver'] if testing else []))

    @app.middleware('http')
    async def private_response(request,call_next):
        response=await call_next(request)
        response.headers['Cache-Control']='no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request,exc):
        return JSONResponse(status_code=422,content={'detail':'Invalid request fields or values','fields':[{'location':list(x['loc']),'type':x['type']} for x in exc.errors()]})

    @app.exception_handler(ValueError)
    async def invalid_value(request,exc):
        return JSONResponse(status_code=400,content={'detail':str(exc)})

    @app.exception_handler(NoResultFound)
    async def missing(request,exc):
        return JSONResponse(status_code=404,content={'detail':'Record unavailable'})

    @app.exception_handler(IntegrityError)
    async def integrity(request,exc):
        return JSONResponse(status_code=409,content={'detail':'Record conflicts with existing data or is unavailable'})

    @app.exception_handler(OperationalError)
    async def busy(request,exc):
        return JSONResponse(status_code=503,content={'detail':'Database temporarily unavailable'})

    auth=HTTPBearer(auto_error=False)
    def authorize(credentials:HTTPAuthorizationCredentials|None=Depends(auth)):
        if mode=='owner':
            if not credentials: raise HTTPException(401,'Sign in required.')
            try: return OwnerAuth(get_repo()).authenticate(credentials.credentials)
            except AccountUnavailable as e: raise HTTPException(503,str(e)) from None
            except LoginError: raise HTTPException(401,'Sign in required.') from None
        expected=token if token is not None else os.getenv('FITNESS_API_TOKEN','')
        if len(expected)<32: raise HTTPException(503,'Set a local FITNESS_API_TOKEN of at least 32 characters')
        if not credentials or not secrets.compare_digest(credentials.credentials.encode(),expected.encode()):
            raise HTTPException(401,'Valid local API token required',headers={'WWW-Authenticate':'Bearer'})
        if 'auth_owner' in get_repo().meta.tables:
            raise HTTPException(503,'Owner account is configured. Start FastAPI in owner mode.')

    def get_repo():
        with lock:
            if app.state.repo is None:
                path=Path(__file__).resolve().parents[1]/'data'/'fitness.db'
                try: app.state.repo=Repository(configured_engine(path))
                except Exception: raise HTTPException(503,'Database unavailable; check configuration and migration.') from None
            if security and (app.state.repo.engine.dialect.name!='postgresql' or 'model_usage' not in app.state.repo.meta.tables):
                raise HTTPException(503,'Production database must be PostgreSQL upgraded to Phase 9C.')
            return app.state.repo

    def user(r=Depends(get_repo)):
        p=ProfileService(r).load()
        if not p or not p['profile']: raise HTTPException(409,'Save your profile first')
        return p['user_id']

    def usage_ledger(r):
        if r.engine.dialect.name=='postgresql' and 'model_usage' in r.meta.tables:
            return PostgresLedger(r.engine)
        if r.engine.dialect.name=='postgresql' and usage_path is None:
            raise HTTPException(503,'Run the Phase 9C database upgrade to enable cloud usage tracking.')
        return ledger

    def tools(r=Depends(get_repo),u=Depends(user)):
        return Tools(r,u)

    R=Annotated[Repository,Depends(get_repo)]
    U=Annotated[str,Depends(user)]
    T=Annotated[Tools,Depends(tools)]
    router=APIRouter(prefix='/api/v1',dependencies=[Depends(authorize)])

    @app.post('/auth/login')
    def login(body:S.Login):
        if mode!='owner': raise HTTPException(404,'Owner login is disabled.')
        try: return OwnerAuth(get_repo()).login(body.username,body.password)
        except AccountUnavailable as e: raise HTTPException(503,str(e)) from None
        except LoginLocked as e: raise HTTPException(429,str(e)) from None
        except LoginError as e: raise HTTPException(401,str(e)) from None

    @app.get('/auth/session')
    def session(owner=Depends(authorize)):
        return {'mode':mode,'authenticated':True}

    @app.post('/auth/logout')
    def logout(credentials:HTTPAuthorizationCredentials|None=Depends(auth)):
        if mode!='owner': raise HTTPException(404,'Owner login is disabled.')
        if credentials:
            try: OwnerAuth(get_repo()).logout(credentials.credentials)
            except AccountUnavailable: pass
        return {'logged_out':True}

    @app.get('/health')
    def health(): return {'status':'ok','mode':deployment,'api_version':'v1'}

    @router.get('/providers')
    def providers(r:R):
        try: return settings(usage_ledger(r),hosted=bool(security))
        except CloudError as e: raise HTTPException(503,str(e)) from None

    @router.get('/profile')
    def profile(r:R): return ProfileService(r).load()

    @router.post('/profile/preview')
    def profile_preview(body:S.Profile):
        return estimate(**body.model_dump(exclude={'preferences'}))

    @router.put('/profile')
    def profile_save(body:S.ProfileSave,r:R):
        ProfileService(r).save(**body.model_dump(exclude={'confirmed'}))
        return ProfileService(r).load()

    @router.get('/foods')
    def foods(r:R,u:U,q:str=Param('',max_length=160)):
        return NutritionService(r).catalog(q)

    @router.post('/foods/manual',status_code=201)
    def manual_food(body:S.Food,r:R,u:U):
        return {'id':NutritionService(r).cache(**body.model_dump())}

    def lookup(q):
        key=os.getenv('USDA_API_KEY','').strip()
        if not key: raise HTTPException(503,'Set USDA_API_KEY in your local server environment')
        try: return usda.search(q,key)
        except (RuntimeError,ValueError,OSError): raise HTTPException(502,'USDA lookup unavailable') from None

    @router.post('/foods/usda/search')
    def usda_search(body:S.Query,u:U):
        rows=lookup(body.query); sid=secrets.token_urlsafe(24)
        with lock:
            for k,v in list(cache.items()):
                if v[0]<=time.monotonic(): del cache[k]
            if len(cache)>=100: cache.pop(next(iter(cache)))
            cache[sid]=(time.monotonic()+900,u,rows)
        return {'search_id':sid,'foods':rows,'expires_in_seconds':900}

    @router.post('/foods/usda/cache',status_code=201)
    def cache_food(body:S.CacheFood,r:R,u:U):
        with lock: record=cache.get(body.search_id)
        if not record or record[0]<=time.monotonic() or record[1]!=u: raise HTTPException(409,'Search expired; search again')
        food=next((x for x in record[2] if x['source_key']==body.source_key),None)
        if not food: raise HTTPException(404,'Food not in search results')
        return {'id':NutritionService(r).cache(**food,preparation=body.preparation)}

    @router.get('/nutrition/{day}')
    def nutrition(day:S.Day,r:R,u:U):
        day_value(day)
        return {'day':day,'entry_count':r.daily_totals(u,day)['entry_count'],'nutrients':NutritionService(r).summary(u,day)}

    @router.get('/meals/{day}')
    def meals(day:S.Day,r:R,u:U): return NutritionService(r).history(u,day_value(day))

    @router.post('/meals/preview')
    def meal(body:S.Meal,t:T): return t.preview_meal(**body.model_dump())

    @router.post('/meals/{meal_id}/repeat')
    def repeat(meal_id:S.ID,body:S.Repeat,t:T):
        action,payload=t.n.repeat(t.user,meal_id,t._day(body.day))
        return {'draft':{'id':action,'kind':'meal','payload':payload}}

    @router.patch('/food-entries/{entry_id}')
    def food_edit(entry_id:S.ID,body:S.Quantity,r:R,u:U):
        NutritionService(r).edit_quantity(u,entry_id,body.grams)
        return {'updated':True}

    def removed(count):
        if not count: raise HTTPException(404,'Record unavailable')
        return {'deleted':True}

    @router.delete('/meals/{meal_id}')
    def meal_delete(meal_id:S.ID,r:R,u:U): return removed(NutritionService(r).delete_meal(u,meal_id))

    @router.get('/exercises')
    def exercises(t:T): return t.f.exercises()

    @router.post('/exercises',status_code=201)
    def new_exercise(body:S.Query,t:T): return {'id':t.f.add_exercise(body.query)}

    @router.get('/plans')
    def plans(t:T): return [dict(p,items=t.f.plan_items(t.user,p['id'])) for p in t.f.plans(t.user)]

    @router.post('/plans',status_code=201)
    def new_plan(body:S.Plan,t:T):
        return {'id':t.f.create_plan(t.user,body.name,[(x.exercise_id,x.sets,x.reps) for x in body.items])}

    @router.delete('/plans/{plan_id}')
    def plan_delete(plan_id:S.ID,t:T): return removed(t.f.delete_plan(t.user,plan_id))

    @router.get('/workouts')
    def workouts(t:T): return [dict(x,items=t.f.sets(t.user,x['id'])) for x in t.f.sessions(t.user)]

    @router.get('/exercises/{exercise_id}/progression')
    def progression(exercise_id:S.ID,t:T): return t.f.progression(t.user,exercise_id)

    @router.post('/workouts/preview')
    def workout(body:S.Workout,t:T): return t.preview_workout(**body.model_dump())

    @router.patch('/workout-sets/{set_id}')
    def edit_set(set_id:S.ID,body:S.EditSet,t:T):
        if not t.f.edit_set(t.user,set_id,body.reps,body.load_kg): raise HTTPException(404,'Set unavailable')
        return {'updated':True}

    @router.delete('/workouts/{session_id}')
    def workout_delete(session_id:S.ID,t:T): return removed(t.f.delete_session(t.user,session_id))

    @router.get('/weight')
    def weight(t:T): return {'entries':t.r.user_rows('weight_entries',t.user),'trend':t.f.weight_trend(t.user)}

    @router.post('/weight/preview')
    def weight_preview(body:S.WeightInput,t:T): return t.preview_weight(**body.model_dump())

    @router.patch('/weight/{entry_id}')
    def edit_weight(entry_id:S.ID,body:S.EditWeight,t:T):
        if not t.r.edit_weight(t.user,entry_id,body.kg): raise HTTPException(404,'Weight unavailable')
        return {'updated':True}

    @router.delete('/weight/{entry_id}')
    def weight_delete(entry_id:S.ID,t:T): return removed(t.r.delete_weight(t.user,entry_id))

    @router.get('/activity')
    def activity(t:T): return t.f.activities(t.user)

    @router.post('/activity/steps/preview')
    def steps(body:S.Steps,t:T): return t.preview_steps(**body.model_dump())

    @router.post('/activity',status_code=201)
    def activity_save(body:S.Activity,t:T):
        return {'id':t.f.log_activity(t.user,t._day(body.day),body.activity_type,duration=body.duration_min)}

    @router.delete('/activity/{entry_id}')
    def activity_delete(entry_id:S.ID,t:T): return removed(t.f.delete_activity(t.user,entry_id))

    @router.get('/progress/{end_day}')
    def progress(end_day:S.Day,r:R,u:U): return ProgressService(r,u).report(end_day)

    @router.get('/export')
    def export(r:R,u:U):
        # One read transaction; exclude chat, API credentials, pending actions and logs.
        with r.engine.connect() as c:
            begin_snapshot(c)
            records={}
            for name in ('users','profiles','goals','nutrition_targets','meals','weight_entries','workout_plans','workout_sessions','activity_entries'):
                table=r.table(name)
                owner=table.c.id if name=='users' else table.c.user_id
                records[name]=[dict(x) for x in c.execute(select(table).where(owner==u)).mappings()]
            for name,parent,fk in [('food_entries','meals','meal_id'),('planned_exercises','workout_plans','plan_id'),('workout_sets','workout_sessions','session_id')]:
                table=r.table(name); p=r.table(parent)
                records[name]=[dict(x) for x in c.execute(select(table).join(p,table.c[fk]==p.c.id).where(p.c.user_id==u)).mappings()]
            for name in ('food_catalog','exercises'):
                records[name]=[dict(x) for x in c.execute(select(r.table(name))).mappings()]
        return JSONResponse(content={'format':'fitness-agent-export-v1','exported_at':now(),'records':records},headers={'Content-Disposition':'attachment; filename="fitness-export.json"'})

    def action(t,aid):
        a=t.r.table('pending_actions')
        with t.r.engine.connect() as c:
            row=c.execute(select(a).where(a.c.user_id==t.user,a.c.id==aid)).mappings().first()
        if not row: raise HTTPException(404,'Action unavailable')
        return dict(row)

    def public_action(row):
        return {**{k:row[k] for k in ('id','kind','session_id','status','created_at','expires_at','result_id')},'payload':json.loads(row['payload'])}

    @router.get('/actions')
    def actions(t:T):
        return [public_action(x) for x in t.r.user_rows('pending_actions',t.user) if x['status']=='pending' and x['expires_at']>now()]

    @router.get('/actions/{action_id}')
    def get_action(action_id:S.ID,t:T):
        row=public_action(action(t,action_id))
        if row['status']=='pending' and row['expires_at']<=now(): row['status']='expired'
        return row

    @router.post('/actions/{action_id}/confirm')
    def confirm(action_id:S.ID,body:S.Confirm,t:T):
        row=action(t,action_id)
        if row['kind']!=body.kind: raise HTTPException(409,'Draft kind has changed; review again')
        try: result=t.confirm(public_action(row))
        except ValueError: raise HTTPException(409,'Draft unavailable or expired') from None
        return {'status':'confirmed','result_id':result}

    @router.post('/actions/{action_id}/cancel')
    def cancel(action_id:S.ID,body:S.Cancel,t:T):
        row=action(t,action_id)
        if row['kind']!=body.kind or not t.cancel(public_action(row)): raise HTTPException(409,'Draft no longer pending')
        return {'status':'cancelled'}

    @router.get('/conversations')
    def conversations(r:R,u:U): return Memory(r,u).sessions()

    @router.post('/conversations',status_code=201)
    def new_conversation(r:R,u:U): return {'id':Memory(r,u).new()}

    @router.get('/conversations/{session_id}')
    def conversation(session_id:S.ID,r:R,u:U):
        m=Memory(r,u)
        messages=m.history(session_id); pending=m.pending(session_id)
        statuses=[{k:a[k] for k in ('id','kind','status','created_at','expires_at','result_id')} for a in r.user_rows('pending_actions',u) if a['session_id']==session_id]
        return {'messages':messages,'pending':pending,'actions':statuses}

    @router.delete('/conversations/{session_id}')
    def delete_conversation(session_id:S.ID,r:R,u:U):
        Memory(r,u).delete(session_id); return {'deleted':True}

    @router.post('/conversations/{session_id}/messages')
    def message(session_id:S.ID,body:S.Message,r:R,u:U):
        # Keep the process guard plus a PostgreSQL session advisory lock.
        # A distinct advisory key avoids deadlocking the normal write transaction.
        if not chat_lock.acquire(blocking=False): raise HTTPException(409,'Another chat request is running')
        guard=None; acquired=False
        try:
            if r.engine.dialect.name=='postgresql':
                guard=r.engine.connect()
                acquired=guard.exec_driver_sql('SELECT pg_try_advisory_lock(812930529)').scalar_one()
                if not acquired: raise HTTPException(409,'Another chat request is running')
            m=Memory(r,u)
            if m.pending(session_id): raise HTTPException(409,'Review pending action first')
            if body.provider!='ollama' and not body.cloud_consent: raise HTTPException(400,'Explicit consent is required for each cloud message')
            try:
                provider=(RuleOnlyProvider() if security else provider_factory(body.model)) if body.provider=='ollama' else CloudProvider(body.provider,usage_ledger(r),cloud_transport)
            except CloudError as e: raise HTTPException(503,str(e)) from None
            history=m.history(session_id,8); m.save(session_id,'user',body.text)
            t=Tools(r,u,session_id); resolver=FoodResolver(t,os.getenv('USDA_API_KEY',''))
            try: result=Agent(provider,t,resolver).run(body.text,history)
            except CloudError as e: raise HTTPException(503,str(e)) from None
            except Exception: raise HTTPException(503,'Coach request failed; check the selected provider or USDA and review pending actions') from None
            m.save(session_id,'assistant',result['text'])
            return result
        finally:
            try:
                if guard is not None:
                    try:
                        if acquired: guard.exec_driver_sql('SELECT pg_advisory_unlock(812930529)')
                    except Exception: guard.invalidate()
                    finally: guard.close()
            finally: chat_lock.release()

    @router.post('/conversations/{session_id}/selection')
    def selection(session_id:S.ID,body:S.Selection,r:R,u:U):
        m=Memory(r,u); pending=m.pending(session_id)
        if not pending or pending['kind']!='selection' or pending['id']!=body.action_id: raise HTTPException(409,'Selection unavailable')
        t=Tools(r,u,session_id)
        d=FoodResolver(t).select({'id':body.action_id,**pending['payload']},body.indices)
        m.save(session_id,'assistant','Selected foods are ready for meal review. No meal has been logged.')
        return {'draft':d}

    app.include_router(router)
    return app

app=create_app()
