"""Resumable GGUF downloads, verified against pinned byte-level hashes."""
from pathlib import Path
import urllib.request as u
import concurrent.futures as futures
import os,time,hashlib,threading
from multimind import ROOT,require
HOME=ROOT/'storage'/'runtime144'
WRITING_KEY='3.5-9-writing'
WRITING_MODEL='Qwen3.5-9B-Writing-DPO-Q4_K_S'
WRITING_REV='d72c777f42d120d0ee2d10b5944f9533a7850fc4'
FILES={'1.7':(1107409472,'b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897'),
       WRITING_KEY:(5351629376,'42538b05fcebeb74156e028d76864d5027febb2ac185c2f2949c06e375cf054b'),
       '4':(2497281312,'f6f851777709861056efcdad3af01da38b31223a3ba26e61a4f8bf3a2195813a'),
       # The upstream Xet ETag is not the byte-level SHA for this artifact.
       # Keep verified hashes for reproducing the retired 8B and 14B runs.
       '8':(5027784512,'120307ba529eb2439d6c430d94104dabd578497bc7bfe7e322b5d9933b449bd4'),
       '14':(9001753984,'5eaa0870bd81ed3b58a630a271234cfa604e43ffb3a19cd68e54a80dd9d52a66'),
       '3.5-9':(5680522464,'03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8')}
def path(k):
    if k == WRITING_KEY: return HOME/(WRITING_MODEL+'.gguf')
    if k == '3.5-9': return HOME/'Qwen3.5-9B-Q4_K_M.gguf'
    return HOME/f'Qwen3-{k}B-Q4_K_M.gguf'
def sha(file):
    with file.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def fetch(k,workers=None):
    workers = int(os.getenv('FETCH_WORKERS', '10')) if workers is None else int(workers)
    require(workers > 0, 'invalid_fetch_workers')
    sz,h=FILES[k]
    dest=path(k)
    HOME.mkdir(parents=True,exist_ok=True)
    if dest.exists():
        require(sha(dest)==h,'unexpected existing file hash')
        return
    part=dest.with_suffix('.partial')
    log=dest.with_suffix('.ranges')
    chunk=16*1024*1024
    if not part.exists():
        with part.open('xb') as f:f.truncate(sz)
        log.write_text('')
    require(part.stat().st_size==sz,'partial length mismatch')
    done=set(map(int,log.read_text().split()))
    total=(sz+chunk-1)//chunk
    lock=threading.Lock()
    start=time.monotonic()
    prev=len(done)
    def readblock(i):
        if i in done:return
        a=i*chunk
        b=min(sz,a+chunk)-1
        for attempt in range(10):
            host='huggingface.co' if attempt%4!=3 else 'hf-mirror.com'
            repo = 'Qwen3.5-9B-GGUF' if k == '3.5-9' else f'Qwen3-{k}B-GGUF'
            url=f'https://{host}/unsloth/{repo}/resolve/main/{dest.name}'
            if k == WRITING_KEY:
                url=f'https://{host}/nuofang/Qwen3.5-9B-Writing-DPO-GGUF/resolve/{WRITING_REV}/{dest.name}'
            try:
                with u.urlopen(u.Request(url,headers={'User-Agent':'Mozilla/5.0','Range':f'bytes={a}-{b}'}),timeout=42) as r:
                    require(r.status==206 and r.headers.get('Content-Range')==f'bytes {a}-{b}/{sz}','range mismatch '+str(r.headers.get('Content-Range')))
                    data=r.read(chunk+1)
                    require(len(data)==b-a+1,'short payload')
                with lock:
                    with part.open('r+b') as f:f.seek(a);f.write(data)
                    with log.open('a') as f:f.write(str(i)+'\n')
                    done.add(i)
                    if len(done)%8==0 or len(done)<=prev+2:print(k,len(done),total,round((len(done)-prev)*16/(time.monotonic()-start),1),'MiB/s',flush=True)
                return
            except Exception as e:
                if attempt in (1,4,8) or i==0:print(i,attempt,str(e)[:100],flush=True)
                time.sleep(min(1+attempt,5))
        raise RuntimeError(i)
    with futures.ThreadPoolExecutor(workers) as pool:list(pool.map(readblock,range(total)))
    require(sha(part)==h,'failed SHA-256')
    part.replace(dest)
    print('verified',dest,flush=True)
if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('sizes',nargs='*',help=', '.join(FILES)+' (default: 1.7 4)')
    for key in parser.parse_args().sizes or ('1.7','4'):
        require(key in FILES,'unknown_model')
        fetch(key)


