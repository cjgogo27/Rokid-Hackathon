"""Build the recording edition from the registered PC-camera tunnel."""
import argparse
import hashlib
import hmac
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import build_opener, HTTPRedirectHandler
from zipfile import ZipFile

from controller_auth import controller_key

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / '神来一手_比赛专用_Agent'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('log', type=Path)
    args = parser.parse_args()
    log = args.log.read_text(encoding='utf8')
    match = re.search(r'https://[a-z0-9-]+[.]trycloudflare[.]com', log)
    if not match or 'Registered tunnel connection' not in log or 'url:http://127.0.0.1:8783' not in log:
        sys.exit('比赛服务的隧道还未就绪。')
    url = match.group()
    with build_opener(NoRedirect()).open(url+'/contest/health',timeout=12) as res:
        if res.status != 200 or json.loads(res.read(500)).get('service') != 'dexh13-contest-v1':
            sys.exit('公网响应用途不符。')
    token = hmac.new(controller_key().encode(), b'dexh13/contest/v1', hashlib.sha256).hexdigest()
    config = ('export const endpoint = '+json.dumps(url)+';\nexport const token = '+json.dumps(token)+';\n').encode()
    cli = shutil.which('aix.cmd') or r'E:\EIR intern\.npm-global\aix.cmd'
    with tempfile.TemporaryDirectory(dir=ROOT/'.runtime') as temp:
        stage=Path(temp)/'agent'
        shutil.copytree(FOLDER,stage)
        (stage/'lib').mkdir(exist_ok=True)
        (stage/'lib/contest.js').write_bytes(config)
        package=Path(temp)/'contest.aix'
        subprocess.run([cli,'pack',str(stage),'-o',str(package)],check=True)
        with ZipFile(package) as arc:
            assert arc.testzip() is None
            assert json.loads(arc.read('app.json'))['permissions']==['INTERNET']
            assert json.loads(arc.read('META-INF/aix/manifest.json'))['agent_id']==(stage/'.aix/agent-id').read_text().strip()
            bundled=arc.read('lib/contest.js')
            assert url.encode() in bundled and token.encode() in bundled
            for name in arc.namelist():
                if name.endswith(('.ink','.js')):
                    data=arc.read(name)
                    assert not any(term in data for term in (b'getUserMedia',b'takePhoto',b'MediaRecorder',b'openCamera',b'ImageCapture'))
        (FOLDER/'lib').mkdir(exist_ok=True)
        (FOLDER/'lib/contest.js').write_bytes(config)
        package.replace(ROOT/'神来一手-比赛现场版.aix')
    print('比赛版源码和 AIX 已更新。')


if __name__=='__main__': main()
