import json,os,sys,subprocess,collections
EXP=sys.argv[1]; ids=set(sys.argv[2].split(',')) if sys.argv[2]!='all' else None
import os,sys; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from _common import ORG,USER,HOST,PG,MINIO,TMP
def psql(sql,inp=None):
    return subprocess.run(['docker','exec','-i',PG,'psql','-U','postgres','-d','electric','-v','ON_ERROR_STOP=1','-q','-t','-A','-c',sql],input=inp,capture_output=True,text=True)
def cols(t):
    r=psql("select column_name from information_schema.columns where table_name='%s'"%t); return set(r.stdout.split())
def ins(table,rows):
    if not rows: return 0
    dbc=cols(table); keys=[k for k in rows[0] if k in dbc]
    cl=','.join('"%s"'%k for k in keys)
    open(''+TMP+'/_batch.json','w').write(json.dumps(rows))
    subprocess.run(['docker','cp',''+TMP+'/_batch.json',PG+':/tmp/_batch.json'],check=True)
    sql="insert into %s (%s) select %s from jsonb_populate_recordset(null::%s, pg_read_file('/tmp/_batch.json')::jsonb) on conflict (id) do nothing"%(table,cl,cl,table)
    r=psql(sql)
    if r.returncode: print('ERR',table,r.stderr[:400]); sys.exit(1)
    return len(rows)
tasks=[t for t in json.load(open(EXP+'/tasks.json')) if ids is None or t['id'] in ids]
tid={t['id'] for t in tasks}
alltask={t['id'] for t in json.load(open(EXP+'/tasks.json'))}
sess=[s for s in json.load(open(EXP+'/sessions.json')) if s['task_id'] in tid or (ids is None and s['task_id'] not in alltask)]
def fix(r):
    r=dict(r)
    if 'organization_id' in r: r['organization_id']=ORG
    for k in('created_by','resource_owner_user_id'):
        if k in r: r[k]=USER
    return r
T=[]
for t in tasks:
    t=fix(t); t['project_id']=None;t['team_id']=None;t['workspace_id']=None;t['github_connection_id']=None;t['archived']=bool(t.get('archived')); T.append(t)
S=[]
for s in sess:
    s=fix(s); s['host_id']=HOST; s['multiplayer_prompting_user_ids']=[]
    if s.get('status') in ('waiting_for_workspace','running','starting'): s['status']='interrupted'
    S.append(s)
E=[]
for s in sess:
    f=EXP+'/events/%s.json'%s['id']
    if os.path.exists(f):
        for e in json.load(open(f)):
            e=fix(e);
            if 'user_id' in e and e['user_id']: e['user_id']=USER
            E.append(e)
import time
A=[{'task_id':t['id'],'organization_id':ORG,'resource_owner_user_id':USER,'permission_level':'edit','granted_by':USER,'created_at':int(time.time()*1000)} for t in T]
print('tasks',ins('tasks',T),'sessions',ins('sessions',S))
B=500
for i in range(0,len(E),B): ins('conversation_events',E[i:i+B])
print('events',len(E))
for a in A:
    r=psql("insert into task_organization_acl (task_id,organization_id,resource_owner_user_id,permission_level,granted_by,created_at) select '%s','%s','%s','edit','%s',%d where not exists (select 1 from task_organization_acl where task_id='%s')"%(a['task_id'],ORG,USER,USER,a['created_at'],a['task_id']))
    if r.returncode: print('ACL ERR',r.stderr[:300])
print('acl',len(A))
