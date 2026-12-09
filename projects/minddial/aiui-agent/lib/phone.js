import { BRIDGE_URL } from './config.js';

export async function queueCall(label, requestId) {
  const base = BRIDGE_URL.trim().replace(/\/+$/, '');
  if (!/^https:\/\//i.test(base)) throw new Error('联动地址需要 HTTPS');
  const response = await fetch(base + '/api/head-call', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ label, requestId }),
    timeout: 6000,
  });
  if (response.status === 409) throw new Error('请先在手机端启动监听');
  if (response.status === 404) throw new Error('请核对配对地址');
  if (!response.ok) throw new Error('服务返回 HTTP ' + response.status);
  const data = await response.json();
  if (!data.ok || data.id !== requestId || typeof data.dryRun !== 'boolean') {
    throw new Error('联动服务响应异常');
  }
  return data;
}
