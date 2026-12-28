"""Short-lived, authenticated localhost llama.cpp for the paired Q4_K_M experiment."""
from fetch144 import HOME, path, sha, FILES
from pathlib import Path
from multimind import ROOT,STORE,read,save,load,digest,require
from contextlib import contextmanager
import json, os, socket, time, subprocess, secrets
from urllib.request import build_opener, ProxyHandler, Request
from urllib.error import HTTPError
from concurrent.futures import ThreadPoolExecutor

OUT=STORE/'validation144'
GPU=Path(os.getenv('MULTIMIND_CUDA_LIB', str(ROOT/'storage/polish-031/gpu/torch/lib')))
NAME='llama-b13404-bin-win-cuda-12.4-x64.zip'
SERVER_SHA='57f5f6d025e631743ab067e2264b2d0d437512c10cca85d558b279fb8ce05c7d'
BACKEND='llama.cpp b13404 CUDA 12.4'
OPTIONS=['--gpu-layers','all','--fit','off','--parallel','8','-c','18432','-b','1536',
         '-ub','512','-fa','on','--no-context-shift','--cache-ram','0','--no-webui']
SAMPLE=dict(temperature=.76,top_k=40,top_p=.91,min_p=0.0,repeat_penalty=1.08,repeat_last_n=384,
            dry_multiplier=50.,dry_base=1.75,dry_allowed_length=9,dry_penalty_last_n=1024,
            dry_sequence_breakers=['<|im_end|>'],samplers=['penalties','dry','top_k','temperature','top_p'])

def server_path():
    override = os.getenv('MULTIMIND_LLAMA_SERVER')
    if override:
        exe = Path(override).expanduser().resolve()
        require(exe.is_file(), 'missing_llama_server')
        return exe
    if os.name != 'nt':
        raise FileNotFoundError(
            'set MULTIMIND_LLAMA_SERVER to a Linux llama-server binary')
    for sub,archive in [('llama',NAME),('build144','server.ranges.bin')]:
        exe=next((HOME/sub).rglob('llama-server.exe'),None)
        if exe is not None:
            import zipfile,hashlib
            require(sha(HOME/archive)==SERVER_SHA,'wrong archive')
            with zipfile.ZipFile(HOME/archive) as z:
                member=next(i for i in z.namelist() if i.endswith('llama-server.exe'))
                require(sha(exe)==hashlib.sha256(z.read(member)).hexdigest(),'server checksum')
            return exe
    raise FileNotFoundError('awaiting server')
def gpu_mib():
    options = {}
    if os.name == 'nt':
        options['creationflags'] = subprocess.CREATE_NO_WINDOW
    return int(subprocess.check_output(
        ['nvidia-smi','--query-gpu=memory.used','--format=csv,noheader,nounits'],
        **options).splitlines()[0])
class Service:
    def __init__(self,port,key):
        self.url=f'http://127.0.0.1:{port}'
        self.key=key
    def api(self,endpoint,body=None,timeout=150):
        req=Request(self.url+endpoint,data=None if body is None else json.dumps(body).encode(),
                    headers={'Content-Type':'application/json','Authorization':'Bearer '+self.key})
        try:
            with build_opener(ProxyHandler({})).open(req,timeout=timeout) as res:return json.load(res)
        except HTTPError as e:
            raise RuntimeError((e.code,e.read()[:450])) from None
    def check_tokenizer(self,t,prompt,strict=True):
        ids=t.encode(prompt,add_special_tokens=False)
        remote=self.api('/tokenize',dict(content=prompt,add_special=False,parse_special=True))['tokens']
        if ids != remote and strict: raise ValueError(f'tokenization mismatch {ids[:10]} {remote[:10]} {len(ids)} {len(remote)}')
        return ids
    def groups(self,items):
        def one(item):
            i,ids,seed,cap,decode=item
            result=self.api('/completion',dict(prompt=ids,stream=False,cache_prompt=False,
                    n_predict=cap,id_slot=i,seed=seed,return_tokens=True,**decode))
            require(not result.get('truncated') and result['tokens_evaluated']==len(ids),'context changed')
            require(result['tokens_predicted']<=cap,'exceeded token cap')
            return dict(text=result['content'].strip(),input_tokens=len(ids),tokens=result['tokens_predicted'],
                eos=result['stop_type']=='eos',stop=result['stop_type'],timings=result['timings'],
                settings=result.get('generation_settings',{}),token_hash=digest(result.get('tokens',[])))
        with ThreadPoolExecutor(8) as pool:return list(pool.map(one,items))

@contextmanager
def server(k,tag,*,options=None,output_dir=None):
    exe=server_path()
    require(sha(path(k))==FILES[k][1],'weights sha256 mismatch')
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    key=secrets.token_hex(24)
    srv=Service(port,key)
    env=os.environ.copy()
    if GPU.is_dir():
        env['PATH']=str(GPU)+os.pathsep+env['PATH']
    env['LLAMA_API_KEY']=key
    cmds=[str(exe),'-m',str(path(k)),'--host','127.0.0.1','--port',str(port),
          *(OPTIONS if options is None else options)]
    directory=OUT if output_dir is None else output_dir
    directory.mkdir(exist_ok=True,parents=True)
    log=directory/f'{tag}-{k}-{time.time_ns()}.log'
    with log.open('wb') as f:
        process_options = {}
        if os.name == 'nt':
            process_options['creationflags'] = subprocess.CREATE_NO_WINDOW
        proc=subprocess.Popen(cmds,env=env,stdout=f,stderr=subprocess.STDOUT,cwd=exe.parent,
                              **process_options)
        try:
            for _ in range(300):
                if proc.poll() is not None:raise RuntimeError((proc.returncode,log.name,load(log)[-1300:]))
                try:
                    if srv.api('/health',timeout=1).get('status')=='ok':break
                except Exception:pass
                time.sleep(.3)
            else:raise TimeoutError('startup')
            print('ready',k,gpu_mib(),log.name,flush=True)
            yield srv
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=7)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()

if __name__=='__main__':
    import sys
    try: sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception: pass
    import lit64 as q
    t=q.tokenizer()
    with server(sys.argv[1],'smoke') as srv:
        prompt='续写一句，雨渐渐停了。'
        ids=srv.check_tokenizer(t,prompt,strict=False)
        replies=srv.groups([(i,ids,42+i,48,SAMPLE) for i in range(8)])
        print([(r['tokens'],r['stop'],r['text'][:12]) for r in replies])
        print({k:v for k,v in replies[0]['settings'].items() if k in SAMPLE})




