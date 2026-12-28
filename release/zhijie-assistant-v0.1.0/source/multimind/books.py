"""Only an explicitly bounded source is ingestible. Knowledge notes are editorial inputs."""
from pathlib import Path
import hashlib
import re
from . import ROOT, read, require

PROFILES = ROOT / "multimind" / "profiles"

def profile(name):
    require(re.fullmatch(r'[\w-]+',name), '资料名无效')
    return read(PROFILES / (name+'.json'))

def source(cfg, override=None):
    path = Path(override or cfg['source'])
    if not path.is_absolute():
        path = PROFILES / path
    # Stop at the first explicit volume boundary. Never fall back to reading a sequel.
    lines=[]
    with path.open('r',encoding='utf-8-sig') as src:
        for s in src:
            lines.append(s.rstrip('\r\n'))
            if s.strip()==cfg['end']:
                break
    require(lines and lines[-1].strip()==cfg['end'],'未找到卷末，已停止')
    fingerprint=hashlib.sha256('\n'.join(lines).encode()).hexdigest()
    require(fingerprint==cfg['sha256'],'卷内原文已改变，请先复核证据与卷界')
    rows=[]
    chapter=0
    for line,raw in enumerate(lines[:-1],1):
        if line<cfg['start']:
            continue
        s=raw.strip()
        head=re.match(cfg['heading'],s)
        if head:
            chapter+=1
            require(int(head[1])==chapter,'章节不连续')
        elif s:
            require(chapter>0,'发现未绑定章节的段落')
            for pos in range(0,len(s),480):
                rows.append(dict(chapter=chapter,line=line,offset=pos,text=s[pos:pos+480]))
    require(chapter==cfg['chapters'] and len(rows)==cfg['blocks'],'缺少正文片段')
    byline={i+1:s.strip() for i,s in enumerate(lines)}
    known=set(cfg['actors'])
    require(cfg['pov'] in known and len(known)>=2,'至少指定两个演员和视角')
    seen=set()
    for note in cfg['facts']:
        require(note['id'] not in seen and note['kind'] in
                ('世界','经历','认知','情感','结构','梦境','未知','常识','写法'), '知识卡类别或编号错误')
        seen.add(note['id'])
        require(set(note['who'])<=known and note['at']>=0,'无效知情人或时间')
        require(note['evidence'] and all(cfg['start']<=n<len(lines) and quote and
                quote in byline[n] for n,quote in note['evidence']), '证据未定位 '+note['id'])
    for key,obj in cfg.get('objects',{}).items():
        require(key in seen and obj['owner'] in known and all(obj['aliases']),'未确认的物品初态')
    require(set(cfg.get('pinned',[]))<=seen,'关键事实缺失')
    return rows

def history(cfg, who, at=None):
    # Order of acquisition is distinct from narrative line numbers.
    return sorted([f for f in cfg['facts'] if who in f['who'] and
                   (at is None or f['at']<=at)],key=lambda f:(f['at'],f['evidence'][0][0]))

def note_text(f):
    return f"{f['kind']}·{f['id']} {f['text']}（原文行{','.join(str(v[0]) for v in f['evidence'])}）"

