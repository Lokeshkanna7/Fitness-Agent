"""Opt-in cloud adapters. Only native tool calls are accepted, never text instructions."""
import json, os, re, sqlite3, uuid
from datetime import datetime, timezone
from pathlib import Path
from contextlib import closing
import httpx

PROVIDERS = {
    'openai': ('OpenAI', 'OPENAI'),
    'gemini': ('Gemini', 'GEMINI'),
    'claude': ('Claude', 'ANTHROPIC'),
}
class CloudError(Exception):
    """Messages are intentionally safe to return to the local client."""

def limit(name, default, minimum, maximum):
    try:
        value = int(os.getenv(name, str(default)))
        if minimum <= value <= maximum:
            return value
    except ValueError:
        pass
    raise CloudError('Invalid cloud limit configuration; check server environment.')

def config(provider):
    name, prefix = PROVIDERS[provider]
    key = os.getenv(prefix+'_API_KEY', '').strip()
    model = os.getenv(prefix+'_MODEL', '').strip()
    enabled = os.getenv('FITNESS_ENABLE_CLOUD_MODELS') == '1'
    valid = bool(re.fullmatch(r'[A-Za-z0-9._:-]{1,100}', model))
    rates = []
    for suffix in ('_INPUT_USD_PER_MILLION', '_OUTPUT_USD_PER_MILLION'):
        try:
            rate = float(os.getenv(prefix+suffix, 'nan'))
            rates.append(rate if 0 <= rate <= 100000 else None)
        except ValueError:
            rates.append(None)
    return dict(id=provider, name=name, key=key, model=model if valid else None,
                available=enabled and bool(key) and valid, rates=rates)

class Ledger:
    """Persistent attempt quota, shared across providers; no messages or credentials."""
    def __init__(self, path): self.path = Path(path)
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("""CREATE TABLE IF NOT EXISTS usage (
            id TEXT PRIMARY KEY, day TEXT NOT NULL, provider TEXT NOT NULL,
            status TEXT NOT NULL, input_tokens INTEGER, output_tokens INTEGER,
            estimate REAL)""")
        return db
    @staticmethod
    def today(): return datetime.now(timezone.utc).date().isoformat()
    def reserve(self, provider, cap):
        aid = uuid.uuid4().hex
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT count(*) FROM usage WHERE day=?',(self.today(),)).fetchone()[0] >= cap:
                raise CloudError('Daily cloud call limit reached. Use Ollama or wait until the next UTC day.')
            db.execute('INSERT INTO usage VALUES (?,?,?, ?,NULL,NULL,NULL)',(aid,self.today(),provider,'attempted'))
        return aid
    def finish(self, aid, status, tokens=None, rates=(None,None)):
        i,o = tokens if tokens else (None,None)
        estimate = (i*rates[0]+o*rates[1])/1_000_000 if None not in (i,o,*rates) else None
        with closing(self.connect()) as db, db:
            db.execute('UPDATE usage SET status=?,input_tokens=?,output_tokens=?,estimate=? WHERE id=?',(status,i,o,estimate,aid))
    def status(self):
        out=dict(day=self.today(),attempts=0,input_tokens=0,output_tokens=0,unknown_usage=0,estimated_usd=None,unpriced_attempts=0)
        if not self.path.exists(): return out
        with closing(self.connect()) as db:
            row=db.execute('SELECT count(*),sum(input_tokens),sum(output_tokens),sum(input_tokens IS NULL OR output_tokens IS NULL),sum(estimate),sum(estimate IS NULL) FROM usage WHERE day=?',(self.today(),)).fetchone()
        out.update(attempts=row[0],input_tokens=row[1] or 0,output_tokens=row[2] or 0,unknown_usage=row[3] or 0,estimated_usd=row[4],unpriced_attempts=row[5] or 0)
        return out

def settings(ledger,hosted=False):
    providers=[dict(id='ollama',name='Built-in rules (no AI API)' if hosted else 'Ollama (local)',available=True,model=None)]
    for p in PROVIDERS:
        c=config(p); providers.append({k:c[k] for k in ('id','name','available','model')})
    return dict(providers=providers, hosted=hosted, daily_limit=limit('FITNESS_CLOUD_DAILY_CALLS',10,1,1000),
                turn_limit=limit('FITNESS_CLOUD_TURN_CALLS',4,1,6),
                output_limit=limit('FITNESS_CLOUD_OUTPUT_TOKENS',2048,128,8192),usage=ledger.status())

def request_json(url, headers, data):
    # Reject redirects, avoid environmental proxies, cap the returned response.
    try:
        with httpx.Client(timeout=45,follow_redirects=False,trust_env=False) as client:
            with client.stream('POST',url,headers=headers,content=data) as result:
                if result.status_code in (401,403): raise CloudError('Cloud authentication or model access failed. Check the server key and model.')
                if result.status_code==429: raise CloudError('Cloud rate or usage limit reached. No fallback was attempted.')
                if result.status_code!=200: raise CloudError('Cloud provider rejected the request. Check model capabilities and provider status.')
                buf=bytearray()
                for chunk in result.iter_bytes():
                    buf.extend(chunk)
                    if len(buf)>4_000_000: raise CloudError('Cloud response exceeded the safety limit.')
                return json.loads(buf)
    except CloudError: raise
    except (httpx.HTTPError,ValueError): raise CloudError('Cloud request failed or timed out. No automatic retry or fallback.') from None

def native_call(name, args, aid):
    if isinstance(args,str): args=json.loads(args)
    if not isinstance(name,str) or not isinstance(args,dict) or not isinstance(aid,str) or not aid:
        raise ValueError('Malformed native tool call')
    return dict(id=aid,function=dict(name=name,arguments=args))

def counts(i,o):
    return (i,o) if all(type(n) is int and n>=0 for n in (i,o)) else None

class CloudProvider:
    def __init__(self, provider, ledger, transport=None):
        self.c=config(provider)
        if not self.c['available']: raise CloudError('Cloud provider is disabled or not configured on the server.')
        self.ledger=ledger; self.transport=transport or request_json
        self.daily=limit('FITNESS_CLOUD_DAILY_CALLS',10,1,1000)
        self.turn=limit('FITNESS_CLOUD_TURN_CALLS',4,1,6)
        self.output=limit('FITNESS_CLOUD_OUTPUT_TOKENS',2048,128,8192)
        self.calls=0; self.memo={}; self.native_ids={}
    def chat(self,messages,tools):
        if self.calls>=self.turn: raise CloudError('Cloud call limit for this message reached. Try a narrower request.')
        p=self.c['id']; model=self.c['model']; key=self.c['key']
        try:
            url,headers,body=self.build(p,model,key,messages,tools)
            data=json.dumps(body,ensure_ascii=False,allow_nan=False).encode()
        except (ValueError,KeyError,TypeError): raise CloudError('Could not prepare cloud request safely.') from None
        if len(data)>65536: raise CloudError('Cloud request is too large. Start a shorter conversation or narrow your query.')
        aid=self.ledger.reserve(p,self.daily); self.calls+=1
        try:
            raw=self.transport(url,headers,data)
        except Exception as e:
            self.ledger.finish(aid,'failed')
            if isinstance(e,CloudError): raise
            raise CloudError('Cloud request failed. No fallback was attempted.') from None
        tokens=None
        try:
            tokens=self.usage(p,raw)
            msg=self.normalize(p,raw)
        except (ValueError,TypeError,KeyError,IndexError,AttributeError):
            self.ledger.finish(aid,'invalid',tokens,self.c['rates'])
            raise CloudError('Cloud provider returned an invalid or blocked response.') from None
        self.ledger.finish(aid,'received',tokens,self.c['rates'])
        return msg
    def build(self,p,model,key,messages,tools):
        system='\n'.join(m['content'] for m in messages if m['role']=='system')
        rest=[m for m in messages if m['role']!='system']
        if p=='openai':
            msg=[]
            for m in messages:
                if m['role']=='tool': msg.append(dict(role='tool',tool_call_id=m['tool_call_id'],content=m['content']))
                else:
                    x=dict(role=m['role'],content=m['content'])
                    if m.get('tool_calls'):
                        x['tool_calls']=[dict(id=c['id'],type='function',function=dict(name=c['function']['name'],arguments=json.dumps(c['function']['arguments']))) for c in m['tool_calls']]
                    msg.append(x)
            return 'https://api.openai.com/v1/chat/completions',{'Authorization':'Bearer '+key,'Content-Type':'application/json'},dict(model=model,messages=msg,tools=tools,max_completion_tokens=self.output,store=False)
        gem=p=='gemini'; msg=[]
        def append(role, parts):
            field='parts' if gem else 'content'
            if msg and msg[-1]['role']==role: msg[-1][field].extend(parts)
            else: msg.append({'role':role,field:parts})
        for m in rest:
            if m['role']=='tool':
                aid=m['tool_call_id']
                if gem:
                    response=dict(name=m['tool_name'],response={'result':json.loads(m['content'])})
                    if self.native_ids.get(aid): response['id']=self.native_ids[aid]
                    append('user',[{'functionResponse':response}])
                else:
                    append('user',[dict(type='tool_result',tool_use_id=aid,content=m['content'],is_error=m.get('tool_error',False))])
            elif m.get('tool_calls'):
                append('model' if gem else 'assistant',self.memo[m['tool_calls'][0]['id']])
            else:
                append('model' if gem and m['role']=='assistant' else m['role'],[{'text':m['content']} if gem else {'type':'text','text':m['content']}])
        f=[t['function'] for t in tools]
        if gem:
            return 'https://generativelanguage.googleapis.com/v1beta/models/'+model+':generateContent',{'x-goog-api-key':key,'Content-Type':'application/json'},dict(systemInstruction={'parts':[{'text':system}]},contents=msg,tools=[{'functionDeclarations':[dict(name=t['name'],description=t['description'],parametersJsonSchema=t['parameters']) for t in f]}],generationConfig={'maxOutputTokens':self.output})
        return 'https://api.anthropic.com/v1/messages',{'x-api-key':key,'anthropic-version':'2023-06-01','Content-Type':'application/json'},dict(model=model,system=system,messages=msg,tools=[dict(name=t['name'],description=t['description'],input_schema=t['parameters']) for t in f],max_tokens=self.output)
    def usage(self,p,raw):
        if p=='gemini':
            u=raw.get('usageMetadata',{})
            return counts(u.get('promptTokenCount'),u.get('candidatesTokenCount',0)+u.get('thoughtsTokenCount',0)) if 'candidatesTokenCount' in u or 'thoughtsTokenCount' in u else None
        u=raw.get('usage',{})
        if p=='openai': return counts(u.get('prompt_tokens'),u.get('completion_tokens'))
        return counts(u.get('input_tokens',0)+u.get('cache_creation_input_tokens',0)+u.get('cache_read_input_tokens',0),u.get('output_tokens')) if 'input_tokens' in u else None
    def normalize(self,p,raw):
        calls=[]; text=[]; finish=None
        if p=='openai':
            choice=raw['choices'][0]; m=choice['message']; finish=choice['finish_reason']
            if finish=='content_filter' or m.get('refusal'): raise ValueError()
            for c in m.get('tool_calls') or []:
                calls.append(native_call(c['function']['name'],c['function']['arguments'],c['id']))
            text=[m.get('content') or '']
            truncated=finish=='length'
        elif p=='gemini':
            choice=raw['candidates'][0]; finish=choice.get('finishReason')
            if finish not in (None,'STOP','MAX_TOKENS'): raise ValueError()
            parts=choice['content']['parts']
            for part in parts:
                if 'functionCall' in part:
                    f=part['functionCall']; aid=f.get('id') or uuid.uuid4().hex
                    calls.append(native_call(f['name'],f.get('args',{}),aid)); self.native_ids[aid]=f.get('id')
                elif not part.get('thought') and 'text' in part: text.append(part['text'])
            truncated=finish=='MAX_TOKENS'
        else:
            finish=raw['stop_reason']; parts=raw['content']
            if finish not in ('end_turn','tool_use','stop_sequence','max_tokens'): raise ValueError()
            for part in parts:
                if part['type']=='tool_use': calls.append(native_call(part['name'],part['input'],part['id']))
                elif part['type']=='text': text.append(part['text'])
            truncated=finish=='max_tokens'
        ids=[c['id'] for c in calls]
        if len(set(ids))!=len(ids) or any(i in self.memo for i in ids): raise ValueError()
        if p!='openai' and calls: self.memo[ids[0]]=parts
        return dict(content='\n'.join(text),tool_calls=calls,done_reason='length' if truncated else 'stop')

class PostgresLedger:
    """Quota and accounting shared across backend restarts using the fitness database."""
    def __init__(self,engine): self.engine=engine
    today=staticmethod(Ledger.today)
    def reserve(self,provider,cap):
        from database.connection import begin_write
        day=self.today(); aid=uuid.uuid4().hex
        with self.engine.begin() as c:
            begin_write(c)
            if c.exec_driver_sql('SELECT count(*) FROM model_usage WHERE day=%s',(day,)).scalar_one()>=cap:
                raise CloudError('Daily cloud call limit reached. Use Ollama or wait until the next UTC day.')
            c.exec_driver_sql('INSERT INTO model_usage (id,day,provider,status) VALUES (%s,%s,%s,%s)',(aid,day,provider,'attempted'))
        return aid
    def finish(self,aid,status,tokens=None,rates=(None,None)):
        i,o=tokens if tokens else (None,None)
        estimate=(i*rates[0]+o*rates[1])/1_000_000 if None not in (i,o,*rates) else None
        with self.engine.begin() as c:
            c.exec_driver_sql('UPDATE model_usage SET status=%s,input_tokens=%s,output_tokens=%s,estimate=%s WHERE id=%s',(status,i,o,estimate,aid))
    def status(self):
        day=self.today()
        with self.engine.connect() as c:
            row=c.exec_driver_sql('''SELECT count(*),sum(input_tokens),sum(output_tokens),
              count(*) FILTER(WHERE input_tokens IS NULL OR output_tokens IS NULL),sum(estimate),
              count(*) FILTER(WHERE estimate IS NULL) FROM model_usage WHERE day=%s''',(day,)).one()
        return dict(day=day,attempts=row[0],input_tokens=int(row[1] or 0),output_tokens=int(row[2] or 0),unknown_usage=row[3],estimated_usd=row[4],unpriced_attempts=row[5])
