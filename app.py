import os, json, logging, uuid, time
from pathlib import Path
from datetime import datetime, timezone
from threading import Lock
import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

app = FastAPI(title='AI Chatbot')
logging.basicConfig(level=logging.INFO, format='%(message)s')
log = logging.getLogger('chatbot')
MODEL = os.getenv('GEMINI_MODEL', 'gemini-3.5-flash-lite')
lock = Lock()
chat_times = []
state = {'model': MODEL, 'timeout': 30, 'provider': 'normal'}

def event(level, name, **fields):
    log.log(level, json.dumps({'timestamp':datetime.now(timezone.utc).isoformat(), 'level':logging.getLevelName(level), 'event':name, 'commit':os.getenv('RENDER_GIT_COMMIT','local'), **fields}))

def admin(request):
    import hmac
    token = os.getenv('MANAGEMENT_TOKEN')
    if not token or not hmac.compare_digest(request.headers.get('authorization',''), 'Bearer '+token):
        raise HTTPException(401,'Management authorization required')

class Chat(BaseModel):
    message: str = Field(min_length=1,max_length=4000)
class Fault(BaseModel):
    fault: str
class Patch(BaseModel):
    model: str | None = None
    timeout: int | None = None
    provider: str | None = None

@app.get('/', response_class=HTMLResponse)
def home(): return Path(__file__).with_name('index.html').read_text()
@app.get('/health')
def health(): return {'status':'alive','commit':os.getenv('RENDER_GIT_COMMIT','local')}
@app.get('/version')
def version(): return {'commit':os.getenv('RENDER_GIT_COMMIT','local')}
@app.get('/admin/config')
def config(request: Request):
    admin(request)
    with lock: return dict(state)
@app.patch('/admin/config')
def patch(body: Patch, request: Request):
    admin(request)
    changes=body.model_dump(exclude_none=True)
    if ('model' in changes and changes['model'] != MODEL) or ('timeout' in changes and not 5 <= changes['timeout'] <= 60) or ('provider' in changes and changes['provider'] != 'normal'):
        raise HTTPException(400,'Configuration outside approved values')
    with lock: state.update(changes); result=dict(state)
    event(logging.INFO,'CONFIG_REPAIRED',fields=list(changes))
    return result
@app.post('/admin/inject-fault')
def inject(body: Fault, request: Request):
    admin(request)
    faults={'invalid_model':{'model':'invalid-demo-model'},'timeout':{'timeout':1},'rate_limit':{'provider':'rate_limit'},'reset':{'model':MODEL,'timeout':30,'provider':'normal'}}
    if body.fault not in faults: raise HTTPException(400,'Unknown fault')
    with lock: state.update(faults[body.fault]); result=dict(state)
    event(logging.WARNING,'DEMO_FAULT_CHANGED',fault=body.fault)
    return result

def generate(message):
    rid=str(uuid.uuid4())
    with lock: cfg=dict(state)
    key=os.getenv('GEMINI_API_KEY')
    try:
        if not key: raise HTTPException(503,'Missing Gemini API key')
        if cfg['provider']=='rate_limit': raise HTTPException(429,'Simulated provider rate limit')
        if cfg['timeout']==1:
            time.sleep(1); raise HTTPException(504,'Simulated provider timeout')
        r=httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{cfg['model']}:generateContent",headers={'x-goog-api-key':key},json={'contents':[{'parts':[{'text':message}]}]},timeout=cfg['timeout'])
        if r.status_code != 200: raise HTTPException(r.status_code if r.status_code in (400,401,403,404,429) else 502,'Gemini request failed')
        answer=r.json()['candidates'][0]['content']['parts'][0]['text']
        event(logging.INFO,'CHAT_SUCCESS',request_id=rid)
        return {'reply':answer,'request_id':rid}
    except HTTPException as e:
        event(logging.ERROR,'CHAT_FAILED',request_id=rid,error_type=e.detail,status=e.status_code,model=cfg['model'],file='app.py'); raise
    except httpx.TimeoutException:
        event(logging.ERROR,'CHAT_FAILED',request_id=rid,error_type='Timeout',status=504,file='app.py'); raise HTTPException(504,'Provider timeout')
    except Exception as e:
        event(logging.ERROR,'CHAT_FAILED',request_id=rid,error_type=type(e).__name__,status=502,file='app.py'); raise HTTPException(502,'Provider response failed')
@app.post('/chat')
def chat(body: Chat, request: Request):
    now = time.monotonic()
    with lock:
        chat_times[:] = [t for t in chat_times if now - t < 60]
        if len(chat_times) >= 10:
            raise HTTPException(429, 'Demo chat rate limit; try again shortly')
        chat_times.append(now)
    return generate(body.message)
@app.post('/admin/verify')
def verify(request: Request):
    admin(request); result=generate('Reply with OK.'); return {'status':'verified','request_id':result['request_id']}
