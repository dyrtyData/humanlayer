#!/usr/bin/env python3
"""Import a task bundle made by selfhost/export-task.py into THIS machine's local HumanLayer.

  python3 selfhost/import-task.py <bundle-dir> [--workdir /path/to/your/clone]

- Rewrites organization, user and host ids to this machine's (read from .env and ~/.humanlayer/riptide/host_id_main).
- --workdir replaces the exporter's working directory (bundle.json: source_working_directories) in the task
  and its sessions, so new sessions start in your own clone of the repo.
- Keeps all other ids, so it is safe to run again (rows that already exist are skipped).
- Uploads binary artifacts to this machine's MinIO and grants the org access to the task (without that row the
  app cannot see the task). Reload the app window (Cmd+R) afterwards.
Imported sessions are history: they can be read but not resumed (the agent's own transcript files are not part
of the bundle). Start a new session in the task to continue the work.
"""
import json, os, shutil, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import ORG, USER, HOST, PG, MINIO, TMP  # noqa: E402

args = sys.argv[1:]
if not args or args[0].startswith('-'):
    print(__doc__); sys.exit(1)
B = os.path.abspath(args[0])
WORKDIR = args[args.index('--workdir') + 1].rstrip('/') if '--workdir' in args else None
meta = json.load(open(B + '/bundle.json'))
assert meta.get('format') == 'humanlayer-task-bundle/1', 'not a task bundle'
SRC_USER, SRC_ORG = meta['source_user_id'], meta['source_organization_id']
SRC_DIRS = meta.get('source_working_directories') or []
MC = '/opt/bitnami/minio-client/bin/mc'
BUCKET = 'riptide-artifacts'
USER_COLS = ('created_by', 'resource_owner_user_id', 'created_by_user_id', 'resolved_by_user_id', 'user_id', 'granted_by')


def psql(sql):
    return subprocess.run(['docker', 'exec', '-i', PG, 'psql', '-U', 'postgres', '-d', 'electric', '-v', 'ON_ERROR_STOP=1',
                           '-q', '-t', '-A', '-c', sql], capture_output=True, text=True)


def columns(t):
    return set(psql(f"select column_name from information_schema.columns where table_name = '{t}'").stdout.split())


def remap_path(p):
    if not (WORKDIR and isinstance(p, str)):
        return p
    for d in sorted(SRC_DIRS, key=len, reverse=True):
        if p == d or p.startswith(d + '/'):
            return WORKDIR + p[len(d):]
    return p


def fix(r):
    r = dict(r)
    if 'organization_id' in r:
        r['organization_id'] = ORG
    for k in USER_COLS:
        if r.get(k) == SRC_USER:
            r[k] = USER
    for k in ('working_directory', 'default_working_directory'):
        if k in r:
            r[k] = remap_path(r[k])
    return r


def insert(table, rs, batch=400):
    if not rs:
        return 0
    cols = columns(table)
    keys = [k for k in rs[0] if k in cols]
    cl = ','.join(f'"{k}"' for k in keys)
    for i in range(0, len(rs), batch):
        open(TMP + '/_task.json', 'w').write(json.dumps(rs[i:i + batch]))
        subprocess.run(['docker', 'cp', TMP + '/_task.json', PG + ':/tmp/_task.json'], check=True)
        r = psql(f"insert into {table} ({cl}) select {cl} from jsonb_populate_recordset(null::{table}, "
                 f"pg_read_file('/tmp/_task.json')::jsonb) on conflict (id) do nothing")
        if r.returncode:
            sys.exit(f'{table}: ' + r.stderr[:500])
    return len(rs)


task = fix(json.load(open(B + '/task.json')))
for k in ('project_id', 'team_id', 'workspace_id', 'github_connection_id'):
    task[k] = None  # those belong to the exporter's org
task['archived'] = bool(task.get('archived'))

sessions = []
ids = {s['id'] for s in json.load(open(B + '/sessions.json'))}
for s in json.load(open(B + '/sessions.json')):
    if s.get('status') == 'draft' and not s.get('num_events'):
        continue  # an unsent composer draft of the exporter's; noise for anyone else
    s = fix(s)
    s['host_id'] = HOST
    s['multiplayer_prompting_user_ids'] = []
    if s.get('status') in ('waiting_for_workspace', 'running', 'starting', 'draft'):
        s['status'] = 'interrupted'
    for k in ('forked_from_session_id', 'handoff_source_session_id'):
        if s.get(k) and s[k] not in ids:
            s[k] = None
    sessions.append(s)

artifacts = [fix(a) for a in json.load(open(B + '/artifacts.json'))]
for a in artifacts:
    if a.get('s3_key'):
        a['s3_key'] = a['s3_key'].replace(SRC_ORG, ORG, 1)
versions = [fix(v) for v in json.load(open(B + '/artifact_versions.json'))]
comments = [fix(c) for c in json.load(open(B + '/artifact_comments.json'))]
for c in comments:
    c['anonymous_author_id'] = None  # public-share guests are not part of the bundle

print(f"importing: {meta['task_name']}")
print('task', insert('tasks', [task]))
print('sessions', insert('sessions', sessions))
n = 0
for s in sessions:
    f = f"{B}/events/{s['id']}.json"
    if os.path.exists(f):
        n += insert('conversation_events', [fix(e) for e in json.load(open(f))], batch=300)
print('conversation events', n)
print('artifacts', insert('artifacts', artifacts))
print('artifact versions', insert('artifact_versions', versions))
# replies after the comments they answer
done, rest = set(), comments[:]
ordered = []
while rest:
    ready = [c for c in rest if not c.get('reply_to_comment_id') or c['reply_to_comment_id'] in done
             or c['reply_to_comment_id'] not in {x['id'] for x in comments}]
    if not ready:
        ready = rest
    ordered += ready
    done |= {c['id'] for c in ready}
    rest = [c for c in rest if c['id'] not in done]
print('artifact comments', insert('artifact_comments', ordered))

# binary files -> MinIO
stage = TMP + '/task-files'
shutil.rmtree(stage, ignore_errors=True)
nb = 0
for a in artifacts:
    src = f"{B}/files/{a['id']}"
    if a.get('storage_type') == 's3' and a.get('s3_key') and os.path.exists(src):
        dst = f"{stage}/{a['s3_key']}"
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        nb += 1
if nb:
    subprocess.run(['docker', 'exec', MINIO, 'rm', '-rf', '/tmp/task-files'])
    subprocess.run(['docker', 'cp', stage, MINIO + ':/tmp/task-files'], check=True)
    r = subprocess.run(['docker', 'exec', MINIO, 'sh', '-c',
                        f'{MC} alias set l http://localhost:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null && '
                        f'{MC} cp --recursive /tmp/task-files/ l/{BUCKET}/ >/dev/null && echo ok'], capture_output=True, text=True)
    print('binary files', nb, r.stdout.strip() or r.stderr[:300])

# without an ACL row the app does not show the task
r = psql(f"insert into task_organization_acl (task_id, organization_id, resource_owner_user_id, permission_level, granted_by, created_at) "
         f"select '{task['id']}', '{ORG}', '{USER}', 'edit', '{USER}', {int(time.time() * 1000)} "
         f"where not exists (select 1 from task_organization_acl where task_id = '{task['id']}')")
print('access', 'ok' if not r.returncode else r.stderr[:300])
print('done. Reload the HumanLayer window (Cmd+R).')
