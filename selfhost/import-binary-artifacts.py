import json,os,sys,glob,subprocess,mimetypes,hashlib,shutil
import os,sys; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from _common import ORG,USER,HOST,PG,MINIO,TMP
BUCKET='riptide-artifacts'; C=MINIO
MC='/opt/bitnami/minio-client/bin/mc'
def sh(*a,**k): return subprocess.run(a,capture_output=True,text=True,**k)
def psql(sql): return sh('docker','exec','-i',PG,'psql','-U','postgres','-d','electric','-v','ON_ERROR_STOP=1','-q','-t','-A','-c',sql)
stage=''+TMP+'/stage'; shutil.rmtree(stage,ignore_errors=True)
rows=[]
for exp in sys.argv[1:]:
    tasks={t['id']:t for t in json.load(open(exp+'/tasks.json'))}
    for lf in glob.glob(exp+'/artifacts/*/_list.json'):
        tid=os.path.basename(os.path.dirname(lf))
        if tid not in tasks: continue
        x=json.load(open(lf)); items=x['artifacts'] if isinstance(x,dict) else x
        for a in items:
            if a['storageType']!='s3': continue
            fn=a['fileName']
            if os.path.basename(fn)=='.DS_Store': continue
            src=f"{exp}/artifacts_binary/{tid}/{fn}"
            if not os.path.exists(src): print('NOFILE',tid,fn); continue
            dst=f"{stage}/{ORG}/{tid}/{fn}"; os.makedirs(os.path.dirname(dst),exist_ok=True); shutil.copy2(src,dst)
            h=hashlib.sha256(open(src,'rb').read()).hexdigest()
            ct=mimetypes.guess_type(fn)[0] or 'application/octet-stream'
            ts=int(tasks[tid]['created_at'])
            rows.append({'task_id':tid,'task_slug':tasks[tid].get('slug'),'resource_owner_user_id':USER,'organization_id':ORG,'file_name':fn,'content':'','content_hash':a.get('contentHash') or h,'created_by':USER,'created_at':ts,'last_updated_at':ts,'frontmatter':{},'storage_type':'s3','s3_key':f'{ORG}/{tid}/{fn}','content_type':ct,'file_size_bytes':os.path.getsize(src),'is_deleted':False})
print('files staged',len(rows))
sh('docker','exec',C,'rm','-rf','/tmp/up'); r=sh('docker','cp',stage,C+':/tmp/up'); print('cp',r.returncode,r.stderr[:200])
r=sh('docker','exec',C,'sh','-c',f'{MC} alias set local http://localhost:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null && {MC} cp --recursive /tmp/up/ local/{BUCKET}/ | tail -2'); print(r.stdout[-300:],r.stderr[-300:])
open(''+TMP+'/_b.json','w').write(json.dumps(rows)); sh('docker','cp',''+TMP+'/_b.json',PG+':/tmp/_b.json')
cols=list(rows[0].keys()); cl=','.join('"%s"'%c for c in cols)
r=psql(f"insert into artifacts ({cl}) select {cl} from jsonb_populate_recordset(null::artifacts, pg_read_file('/tmp/_b.json')::jsonb) on conflict do nothing"); print('db',r.returncode,r.stderr[:300])
