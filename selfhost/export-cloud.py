import json,os,subprocess,sys,tempfile
def run(a):
    f=tempfile.NamedTemporaryFile('w+',delete=False,suffix='.out'); f.close()
    r=subprocess.run(['bunx','@humanlayer/cli@latest','api',*a],stdout=open(f.name,'w'),stderr=subprocess.PIPE,text=True)
    t=open(f.name).read(); os.unlink(f.name); return t,r.returncode,r.stderr
org=sys.argv[1]  # label for the output folder, e.g. MyOrg
out=os.path.expanduser(f'~/.humanlayer/cloud-export/{org}'); os.makedirs(out,exist_ok=True)
def hl(*a):
    txt,rc,err=run(a); txt=txt.strip()
    i=min([x for x in (txt.find('{'),txt.find('[')) if x>=0],default=-1)
    if rc or i<0: return None,(err+txt)[-300:]
    try: return json.loads(txt[i:]),None
    except Exception as e: return None,'parse '+str(e)+txt[:200]
def save(p,d): open(os.path.join(out,p),'w').write(json.dumps(d,indent=1))
def paged(name,*a,lim=100):
    rows=[];off=0
    while True:
        d,e=hl(*a,'--limit',str(lim),'--offset',str(off))
        if d is None: print('ERR',name,e,flush=True); break
        r=d.get('rows',d) if isinstance(d,dict) else d
        rows+=r; print(name,len(rows),flush=True)
        if len(r)<lim: break
        off+=lim
    return rows
tasks=paged('tasks','tasks','list'); save('tasks.json',tasks)
sessions=paged('sessions','sessions','list'); save('sessions.json',sessions)
os.makedirs(out+'/events',exist_ok=True); os.makedirs(out+'/artifacts',exist_ok=True)
for i,s in enumerate(sessions):
    p=f"{out}/events/{s['id']}.json"
    if os.path.exists(p): continue
    rows=[];off=0
    while True:
        d,e=hl('sessions','events','list','--session-id',s['id'],'--limit','1000','--offset',str(off))
        if d is None: print('ERR events',s['id'],e,flush=True); rows=None; break
        r=d.get('rows',d) if isinstance(d,dict) else d
        rows+=r
        if len(r)<1000: break
        off+=1000
    if rows is not None: save(f"events/{s['id']}.json",rows)
    print('events',i+1,'/',len(sessions),flush=True)
def raw(*a):
    t,rc,err=run(a); return t,rc
for t in tasks:
    d,e=hl('artifacts','list','--task-id',t['id'])
    if d is None: print('ERR artifacts',t['id'],e,flush=True); continue
    os.makedirs(f"{out}/artifacts/{t['id']}",exist_ok=True)
    save(f"artifacts/{t['id']}/_list.json",d)
    for a in d.get('artifacts',[]):
        fn=a['fileName']; o,rc=raw('artifacts','get','--task-id',t['id'],'--file-name',fn)
        if rc: print('ERR get',fn,flush=True); continue
        i=o.find('{'); body=o[i:] if i>=0 else o
        open(f"{out}/artifacts/{t['id']}/{fn.replace('/','__')}.get.json",'w').write(body)
        try: meta=json.loads(body)
        except Exception: meta={}
        if meta.get('storageType')=='s3' and meta.get('downloadUrl'):  # presigned URL expires: download NOW
            dest=f"{out}/artifacts_binary/{t['id']}/{fn}"; os.makedirs(os.path.dirname(dest),exist_ok=True)
            subprocess.run(['curl','-sf','-o',dest,meta['downloadUrl']])
    print('artifacts task',t['id'],len(d.get('artifacts',[])),flush=True)
for arch in ('false','true'):
    d,e=hl('projects','v2','list','--archived',arch)
    if d is not None: save(f'projects.archived-{arch}.json',d)
d,e=hl('organization','members','list')
if d is not None: save('members.json',d)
print('DONE',flush=True)
