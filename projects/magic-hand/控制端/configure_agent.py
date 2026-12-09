import argparse
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from controller_auth import controller_key, issue_device_token, route_proof

ROOT = Path(__file__).resolve().parent.parent
AGENT = ROOT / '神来一手_Agent'
CONFIG = Path('lib/connection.js')


def connection_settings(script):
    # The AIX compiler can minify whitespace and switch to template literals.
    text = script.decode('utf8').strip()
    fields = re.findall(r'''export\s+const\s+(\w+)\s*=\s*(["'`])([a-zA-Z0-9._:/-]+)\2\s*;''', text)
    result = {name: value for name, _, value in fields}
    if len(fields) != 5 or set(result) != {'endpoint', 'protocol', 'token', 'challenge', 'proof'}:
        raise ValueError('AIX 连接参数不完整')
    return result


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def https_origin(address):
    url = urlsplit(address.strip())
    if (url.scheme != 'https' or not url.hostname or url.path not in ('', '/')
            or url.query or url.fragment or url.username is not None or url.password is not None
            or not re.fullmatch(r'[a-zA-Z0-9.-]+(?::[0-9]{1,5})?', url.netloc)):
        raise ValueError('请输入 HTTPS 根地址')
    if url.port == 0:
        raise ValueError('端口无效')
    return 'https://' + url.netloc


def registered_local_tunnel(origin):
    for name in ('dexh13-tunnel.err', 'tunnel.err'):
        path = ROOT / '.runtime' / name
        if not path.is_file():
            continue
        try:
            log = path.read_text(encoding='utf8', errors='replace')
        except OSError:
            continue
        addresses = re.findall(r'https://[a-z0-9-]+[.]trycloudflare[.]com', log)
        if (addresses and addresses[-1] == origin and 'Registered tunnel connection' in log
                and re.search(r'url:http://127[.]0[.]0[.]1:8765(?:\s|\])', log)):
            return True
    return False


def verify_route(origin, key):
    challenge = secrets.token_hex(16)
    req = Request(origin + '/v1/health?challenge=' + challenge, headers={'Cache-Control': 'no-cache'})
    client = build_opener(NoRedirect())
    try:
        with client.open(req, timeout=8) as response:
            if response.status != 200:
                raise ValueError('健康检查响应异常')
            data = response.read(4097)
    except HTTPError as exc:
        if exc.code != 501 or not registered_local_tunnel(origin):
            raise
        # Older controllers expose authenticated status and have no GET handler.
        req = Request(origin + '/v1/status', data=b'', headers={
            'Authorization': 'Bearer ' + issue_device_token(key)})
        with client.open(req, timeout=8) as response:
            if response.status != 200 or json.loads(response.read(4097)).get('modes') != ['rps', 'follow']:
                raise ValueError('旧版控制端状态不匹配')
        return 'status'
    if len(data) > 4096:
        raise ValueError('返回内容与灵巧手服务不符')
    data = json.loads(data)
    if (not isinstance(data, dict) or data.get('service') != 'dexh13'
            or data.get('backend') != 'device' or data.get('modes') != ['rps', 'follow']
            or not isinstance(data.get('proof'), str)
            or not hmac.compare_digest(data['proof'].encode(), route_proof(key, challenge).encode())):
        raise ValueError('地址未能验证为本机 DexH13 真手控制端')
    return 'challenge'


def publish(origin, key, cli=None):
    protocol = verify_route(origin, key)
    challenge = secrets.token_hex(16)
    content = ('export const endpoint = ' + json.dumps(origin) + ';\n'
               'export const protocol = ' + json.dumps(protocol) + ';\n'
               'export const token = ' + json.dumps(issue_device_token(key)) + ';\n'
               'export const challenge = ' + json.dumps(challenge) + ';\n'
               'export const proof = ' + json.dumps(route_proof(key, challenge)) + ';\n').encode()
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        stage = Path(folder)
        config = stage / 'connection.js'
        config.write_bytes(content)
        if cli:
            staged_agent = stage / AGENT.name
            shutil.copytree(AGENT, staged_agent)
            (staged_agent / CONFIG).write_bytes(content)
            package = stage / 'verified.aix'
            subprocess.run([cli, 'pack', str(staged_agent), '-o', str(package)], check=True)
            with zipfile.ZipFile(package) as arc:
                manifest = json.loads(arc.read('META-INF/aix/manifest.json'))
                if (arc.testzip() or connection_settings(arc.read(CONFIG.as_posix())) != connection_settings(content)
                        or manifest['agent_id'] != (AGENT / '.aix/agent-id').read_text().strip()):
                    raise ValueError('AIX 地址或 Agent ID 校验失败')
        target = AGENT / CONFIG
        previous = target.read_bytes()
        os.replace(config, target)
        if cli:
            try:
                os.replace(package, ROOT / '神来一手.aix')
            except OSError:
                config.write_bytes(previous)
                os.replace(config, target)
                raise


def main():
    parser = argparse.ArgumentParser(description='核对已建立的 HTTPS 通道并更新灵巧手 Agent')
    parser.add_argument('url', help='现有灵巧手通道的 HTTPS 根地址')
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--check', action='store_true', help='仅检查地址')
    actions.add_argument('--pack', action='store_true', help='一并构建并校验正式 AIX')
    args = parser.parse_args()
    try:
        origin = https_origin(args.url)
        key = controller_key().encode()
        if args.check:
            verify_route(origin, key)
            print('地址已确认为本机 DexH13 真手控制端。')
            return
        cli = None
        if args.pack:
            cli = shutil.which('aix.cmd') or r'E:\EIR intern\.npm-global\aix.cmd'
            if not Path(cli).is_file():
                raise ValueError('找不到 Rokid AIX CLI')
        publish(origin, key, cli)
        print('已验证地址并更新' + ('源码和神来一手.aix。' if cli else '源码。'))
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        parser.exit(1, f'连接配置失败：{exc}\n')


if __name__ == '__main__':
    main()
