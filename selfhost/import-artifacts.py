import json,os,sys,glob,subprocess,time
import os,sys; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from _common import ORG,USER,HOST,PG,MINIO,TMP
def psql(sql):
    return subprocess.run(['docker','exec','-i',PG,'psql','-U','postgres','-d','electric','-v','ON_ERROR_STOP=1','-q','-t','-A','-c',sql],capture_output=True,text=True)
def load(path,rows,table,cols):
    open(''+TMP+'/_a.json','w').write(json.dumps(rows))
    subprocess.run(['docker','cp',''+TMP+'/_a.json',PG+':/tmp/_a.json'],check=True)
    cl=','.join('"%s"'%c for c in cols)
    r=psql("insert into %s (%s) select %s from jsonb_populate_recordset(null::%s, pg_read_file('/tmp/_a.json')::jsonb) on conflict do nothing"%(table,cl,cl,table))
    if r.returncode: print('ERR',r.stderr[:300]); sys.exit(1)
now=int(time.time()*1000); total=0
for exp in sys.argv[1:]:
    tasks={t['id']:t for t in json.load(open(exp+'/tasks.json'))}
    rows=[]
    for lf in glob.glob(exp+'/artifacts/*/_list.json'):
        tid=os.path.basename(os.path.dirname(lf))
        if tid not in tasks: print('skip (no task)',tid); continue
        x=json.load(open(lf)); items=x['artifacts'] if isinstance(x,dict) else x
        for a in items:
            if a['storageType']!='postgres': continue
            fn=a['fileName']; g=f"{os.path.dirname(lf)}/{fn}.get.json"
            if not os.path.exists(g): g=f"{os.path.dirname(lf)}/{fn.replace('/','__')}.get.json"
            if not os.path.exists(g): print('MISSING',tid,fn); continue
            j=json.load(open(g)); content=j.get('content') or ''
            ts=int(tasks[tid]['created_at'])
            rows.append({'task_id':tid,'task_slug':tasks[tid].get('slug'),'resource_owner_user_id':USER,'organization_id':ORG,'file_name':fn,'content':content,'content_hash':j.get('contentHash') or a['contentHash'],'created_by':USER,'created_at':ts,'last_updated_at':ts,'frontmatter':{},'storage_type':'postgres','is_deleted':False})
    for i in range(0,len(rows),40): load(None,rows[i:i+40],'artifacts',list(rows[0].keys()))
    # versions
    r=psql("insert into artifact_versions (artifact_id,task_id,task_slug,resource_owner_user_id,organization_id,content,content_hash,created_by,created_at,version_number) select id,task_id,task_slug,resource_owner_user_id,organization_id,content,content_hash,created_by,created_at,1 from artifacts a where not exists (select 1 from artifact_versions v where v.artifact_id=a.id)")
    print(exp,'artifacts',len(rows),r.stderr[:200]); total+=len(rows)
print('total',total)
