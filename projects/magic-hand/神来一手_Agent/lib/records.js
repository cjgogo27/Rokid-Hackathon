const FOLDER = 'glass-sop-v2';

async function folder() {
  if (!navigator.storage || !navigator.storage.getDirectory) {
    throw new Error('当前 AIUI 运行时缺少文件存储，请更新眼镜资源包。');
  }
  const root = await navigator.storage.getDirectory();
  return root.getDirectoryHandle(FOLDER, { create: true });
}

async function directory(id, create = false) {
  return (await folder()).getDirectoryHandle(id, { create });
}

async function write(dir, name, data) {
  const file = await dir.getFileHandle(name, { create: true });
  const stream = await file.createWritable();
  await stream.write(data);
  await stream.close();
}

export async function save(record) {
  await write(await directory(record.id), 'record.json', new Blob([JSON.stringify(record)], { type: 'application/json' }));
}

export async function createRecord(start = Date.now()) {
  const record = { id: 'r-' + start + '-' + Math.random().toString(36).slice(2, 8),
    start, title: '操作记录', frames: [], steps: [], cursor: 0, state: 'draft' };
  await directory(record.id, true);
  await save(record);
  return record;
}

export async function recordingRecord(videoId, name) {
  if (!/^[0-9a-f]{24}$/.test(videoId)) throw new Error('录屏编号无效。');
  const id = 'r-video-' + videoId;
  const dir = await directory(id, true);
  try {
    const handle = await dir.getFileHandle('record.json', {create:false});
    const file = await handle.getFile();
    return JSON.parse(new TextDecoder().decode(await file.arrayBuffer()));
  } catch (e) { if (e.name !== 'NotFoundError') throw e; }
  const record = {id, start:Date.now(), title:name, frames:[], steps:[], cursor:0, state:'draft'};
  await save(record);
  return record;
}

export async function listRecords() {
  const root = await folder();
  const records = [];
  for (const [name, dir] of root) {
    if (dir.kind !== 'directory' || !name.startsWith('r-')) continue;
    let file;
    try { file = await dir.getFileHandle('record.json', { create: false }); }
    catch (error) { if (error.name === 'NotFoundError') continue; throw error; }
    const blob = await file.getFile();
    const record = JSON.parse(new TextDecoder().decode(await blob.arrayBuffer()));
    if (record.frames.length) records.push(record);
  }
  return records.sort((a, b) => b.start - a.start);
}

export async function addFrame(record, blob, ms, manual) {
  const id = record.frames.length + 1;
  await write(await directory(record.id), id + '.jpg', blob);
  const frame = { id, ms, manual };
  const updated = { ...record, frames: [...record.frames, frame] };
  await save(updated);
  record.frames = updated.frames;
}

export async function readFrame(record, id) {
  const file = await (await directory(record.id)).getFileHandle(id + '.jpg', { create: false });
  return file.getFile();
}

export async function saveObservation(record, candidates, decision) {
  const dir = await directory(record.id);
  const frames = [...record.frames], steps = [...record.steps];
  for (const picked of decision.steps) {
    const shot = candidates.find(f => f.seq === picked.seq);
    const id = frames.length + 1;
    await write(dir, id + '.jpg', shot.blob);
    frames.push({ id, ms: Math.max(0, shot.time - record.start), source:'model' });
    steps.push({ first:id, last:id, photo:id, action:picked.action, detail:picked.detail, check:picked.check });
  }
  const updated = { ...record, frames, steps, cursor:frames.length, state:'ready',
    title:record.steps.length ? record.title : (decision.title || steps[0].action) };
  await save(updated);
  Object.assign(record, updated);
}

export function timestamp(ms) {
  const sec = Math.floor(ms / 1000);
  return String(Math.floor(sec / 60)).padStart(2, '0') + ':' + String(sec % 60).padStart(2, '0');
}
