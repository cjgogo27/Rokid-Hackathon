export async function dataUrl(blob) {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let binary = '';
  for (let i = 0; i < bytes.length; i += 8192) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
  }
  const mime = bytes[0] === 0xff && bytes[1] === 0xd8 ? 'image/jpeg' :
    bytes[0] === 0x89 && bytes[1] === 0x50 ? 'image/png' :
    bytes[0] === 0x52 && bytes[8] === 0x57 ? 'image/webp' : blob.type;
  return 'data:' + mime + ';base64,' + btoa(binary);
}

async function timed(promise, ms, message) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(message)), ms);
    })]);
  } finally { clearTimeout(timer); }
}

export async function checkModel() {
  if (typeof LanguageModel === 'undefined' ||
      await timed(LanguageModel.availability(), 12000, '模型检查超时，请确认眼镜联网。') !== 'available') {
    throw new Error('Rokid 内置模型暂不可用，请确认眼镜联网并重试。');
  }
}

export async function askModel(system, content) {
  let session;
  let expired = false;
  try {
    const creation = LanguageModel.create({ initialPrompts: [{ role: 'system', content: system }] }).then(s => {
      if (expired) { s.destroy(); throw new Error('模型准备超时'); }
      return s;
    });
    session = await timed(creation, 20000, '模型准备超时，请联网后重试。');
    return await timed(session.prompt([{ role: 'user', content }]), 65000, '模型响应超时，请检查网络。');
  } finally {
    expired = true;
    if (session) session.destroy();
  }
}
