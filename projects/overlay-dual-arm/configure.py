import argparse
import json
from pathlib import Path
import secrets
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parent


def configure(url):
    url=url.rstrip('/')
    parts=urlsplit(url)
    if parts.scheme!='https' or not parts.hostname or parts.path or parts.query or parts.fragment or parts.username or parts.password:
        raise ValueError('请输入 HTTPS 根地址')
    path=ROOT/'sim/access.key'
    if not path.exists():
        with path.open('x') as f:f.write(secrets.token_urlsafe(32))
    key=path.read_text().strip()
    if len(key)<30:raise ValueError('服务端凭据为空')
    (ROOT/'叠影双臂_Agent/lib/connection.js').write_text(
        'export const endpoint = '+json.dumps(url)+';\nexport const token = '+json.dumps(key)+';\n',encoding='utf8')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('url')
    configure(p.parse_args().url)
