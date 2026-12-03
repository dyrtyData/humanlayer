"""Shared settings for the cloud-export import scripts. Auto-detects the local org / user / host."""
import os,re,subprocess
ROOT=os.path.abspath(os.path.join(os.path.dirname(__file__),'..'))
PG=os.environ.get('HL_PG_CONTAINER','devstk-main-postgres-1')
MINIO=os.environ.get('HL_MINIO_CONTAINER','devstk-main-minio-1')
TMP=os.environ.get('HL_TMP','/tmp/hl-import'); os.makedirs(TMP,exist_ok=True)
def _env(name):
    for l in open(os.path.join(ROOT,'.env')):
        m=re.match(r'%s=(.*)$'%name,l.strip())
        if m: return m.group(1).strip('"\'')
USER=os.environ.get('HL_USER') or _env('RIPTIDE_DAEMON_USER_ID')
ORG=os.environ.get('HL_ORG') or _env('RIPTIDE_DAEMON_ORGANIZATION_ID')
HOST=os.environ.get('HL_HOST') or open(os.path.expanduser('~/.humanlayer/riptide/host_id_main')).read().strip()
assert USER and ORG and HOST,'could not detect HL_USER / HL_ORG / HL_HOST - set them as env vars'
