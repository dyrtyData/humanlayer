#!/usr/bin/env python3
"""Export ONE task from the local HumanLayer database into a self-contained bundle folder.

  python3 selfhost/export-task.py <task-id|slug> <out-dir>

The bundle holds every row that belongs to the task (task, sessions, conversation events, artifacts, artifact
version history, artifact comments) plus the binary artifact files from MinIO. Import it on another machine with
selfhost/import-task.py. Rows are written as plain JSON (column names = database columns), so the bundle can be
committed to git and read by humans. The source machine's ids are kept; the importer remaps organization, user,
host and working-directory paths to the target machine.
"""
import json, os, re, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import ORG, USER, PG, MINIO  # noqa: E402

if len(sys.argv) != 3:
    print(__doc__); sys.exit(1)
KEY, OUT = sys.argv[1], os.path.abspath(sys.argv[2])
MC = '/opt/bitnami/minio-client/bin/mc'
BUCKET = 'riptide-artifacts'


def q(sql):
    r = subprocess.run(['docker', 'exec', '-i', PG, 'psql', '-U', 'postgres', '-d', 'electric', '-v', 'ON_ERROR_STOP=1',
                        '-q', '-t', '-A', '-c', sql], capture_output=True, text=True)
    if r.returncode:
        sys.exit('query failed: ' + r.stderr[:400])
    return r.stdout.strip()


def rows(sql):
    return json.loads(q(f"select coalesce(json_agg(x order by x.created_at), '[]') from ({sql}) x") or '[]')


key = KEY.replace("'", "''")
task = rows(f"select * from tasks where organization_id = '{ORG}' and (id::text = '{key}' or slug = '{key}')")
if len(task) != 1:
    sys.exit(f'task "{KEY}" not found (or ambiguous) in org {ORG}')
task = task[0]
TID = task['id']
print(f"task: {task['name']}  ({task['slug']}, {TID})")

sessions = rows(f"select * from sessions where task_id = '{TID}'")
artifacts = rows(f"select * from artifacts where task_id = '{TID}'")
versions = rows(f"select * from artifact_versions where task_id = '{TID}'")
comments = rows(f"select * from artifact_comments where task_id = '{TID}'")

os.makedirs(OUT + '/events', exist_ok=True)
n_events = 0
for s in sessions:
    ev = rows(f"select * from conversation_events where session_id = '{s['id']}'")
    n_events += len(ev)
    json.dump(ev, open(f"{OUT}/events/{s['id']}.json", 'w'), indent=1)

# binary artifacts: copy the bytes out of MinIO
os.makedirs(OUT + '/files', exist_ok=True)
subprocess.run(['docker', 'exec', MINIO, 'sh', '-c',
                f'{MC} alias set l http://localhost:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null'], check=True)
n_files = 0
for a in artifacts:
    if a.get('storage_type') == 's3' and a.get('s3_key') and not a.get('is_deleted'):
        r = subprocess.run(['docker', 'exec', MINIO, MC, 'cat', f"l/{BUCKET}/{a['s3_key']}"], capture_output=True)
        if r.returncode:
            print('  could not read', a['file_name'], r.stderr[:200]); continue
        dst = f"{OUT}/files/{a['id']}"  # by artifact id: no path or name clashes
        open(dst, 'wb').write(r.stdout); n_files += 1

for name, data in (('task', task), ('sessions', sessions), ('artifacts', artifacts), ('artifact_versions', versions),
                   ('artifact_comments', comments)):
    json.dump(data, open(f'{OUT}/{name}.json', 'w'), indent=1)

workdirs = sorted({s.get('working_directory') for s in sessions if s.get('working_directory')} |
                  ({task['default_working_directory']} if task.get('default_working_directory') else set()))
meta = {
    'format': 'humanlayer-task-bundle/1',
    'exported_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
    'task_id': TID, 'task_slug': task['slug'], 'task_name': task['name'],
    'source_organization_id': ORG, 'source_user_id': USER,
    'source_working_directories': workdirs,
    'counts': {'sessions': len(sessions), 'conversation_events': n_events, 'artifacts': len(artifacts),
               'artifact_versions': len(versions), 'artifact_comments': len(comments), 'binary_files': n_files},
}
json.dump(meta, open(f'{OUT}/bundle.json', 'w'), indent=1)
print(json.dumps(meta['counts']))
print('working directories on this machine:', ', '.join(workdirs) or '(none)')


def git(*a):
    r = subprocess.run(['git', '-C', OUT, *a], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ''


# a README for whoever receives the bundle (only if none exists: an existing one may have been edited by hand)
tpl = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'task-export-README.template.md')
if not os.path.exists(OUT + '/README.md') and os.path.exists(tpl):
    top = git('rev-parse', '--show-toplevel')
    c = meta['counts']
    subs = {
        'TASK_NAME': task['name'], 'SLUG': task['slug'], 'DATE': time.strftime('%Y-%m-%d'),
        'SRC_WORKDIR': (task.get('default_working_directory') or (workdirs[0] if workdirs else '<your working directory>')),
        'REPO_URL': git('remote', 'get-url', 'origin') or '<URL of this repo>',
        'REPO_NAME': os.path.basename(top) if top else '<repo-name>',
        'BUNDLE_DIR': os.path.relpath(OUT, top) if top else os.path.basename(OUT),
        'N_SESSIONS': c['sessions'], 'N_EVENTS': f"{c['conversation_events']:,}", 'N_ARTIFACTS': c['artifacts'],
        'N_VERSIONS': c['artifact_versions'], 'N_COMMENTS': c['artifact_comments'], 'N_FILES': c['binary_files'],
    }
    text = open(tpl).read()
    for k, v in subs.items():
        text = text.replace('{{' + k + '}}', str(v))
    open(OUT + '/README.md', 'w').write(text)
    print('wrote README.md for the recipient (review it before committing)')

# warn about anything that looks like a secret before the bundle is shared
PAT = re.compile(r'(sk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}|sk_(?:live|test)_[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}'
                 r'|AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|eyJ[A-Za-z0-9_-]{20,}\.eyJ[A-Za-z0-9_-]{20,})')
hits = []
for root, _, fs in os.walk(OUT):
    for f in fs:
        if root.endswith('/files'):
            continue
        p = os.path.join(root, f)
        for m in PAT.finditer(open(p, errors='ignore').read()):
            hits.append((os.path.relpath(p, OUT), m.group(0)[:8] + '…'))
if hits:
    print(f'\nWARNING: {len(hits)} possible secret(s) found. Review before sharing:')
    for p, h in hits[:30]:
        print('  ', p, h)
else:
    print('secret scan: nothing found')
