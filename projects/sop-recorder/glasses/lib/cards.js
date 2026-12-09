import { readFrame, timestamp } from './records.js';

export function fitImage(ctx, bitmap, x, y, width, height) {
  const scale = Math.min(width / bitmap.width, height / bitmap.height);
  const w = bitmap.width * scale, h = bitmap.height * scale;
  ctx.drawImage(bitmap, x + (width - w) / 2, y + (height - h) / 2, w, h);
}

function writeLines(ctx, text, x, y, width, lineHeight) {
  let line = '';
  for (const c of text) {
    if (line && ctx.measureText(line + c).width > width) {
      ctx.fillText(line, x, y);
      y += lineHeight;
      line = '';
    }
    line += c;
  }
  if (line) { ctx.fillText(line, x, y); y += lineHeight; }
  return y;
}

export async function exportCards(record, progress) {
  const library = navigator.mediaLibrary;
  if (!library || !library.save) throw new Error('当前运行时不支持相册导出，手册仍可在这里翻阅。');
  const status = await library.requestAuthorization('add', 'image');
  if (status !== 'granted' && status !== 'limited') throw new Error('保存到相册需要新增图片权限。');
  for (let i = 0; i < record.steps.length; i++) {
    progress(i + 1);
    const step = record.steps[i];
    const frame = record.frames[step.photo - 1];
    const bitmap = await createImageBitmap(await readFrame(record, step.photo));
    try {
      const canvas = new Canvas(800, 980);
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#f8faf9'; ctx.fillRect(0, 0, 800, 980);
      ctx.fillStyle = '#17443d'; ctx.font = '24px sans-serif';
      ctx.fillText('随手成册  /  实拍手册     ' + (i + 1) + ' / ' + record.steps.length, 32, 50);
      ctx.fillStyle = '#101b18'; ctx.font = 'bold 36px sans-serif';
      const imageTop = writeLines(ctx, step.action, 32, 113, 736, 48) + 8;
      ctx.fillStyle = '#1c2524'; ctx.fillRect(32, imageTop, 736, 350);
      fitImage(ctx, bitmap, 32, imageTop, 736, 350);
      ctx.fillStyle = '#324f49'; ctx.font = '22px sans-serif';
      ctx.fillText('原图 ' + frame.id + '   ·   ' + timestamp(frame.ms) + '   ·   AI 整理，请对照画面复核', 32, imageTop + 390);
      ctx.fillStyle = '#131b19'; ctx.font = '26px sans-serif';
      const nextY = writeLines(ctx, step.detail, 32, imageTop + 447, 736, 38);
      if (step.check) writeLines(ctx, '复核要点  ' + step.check, 32, nextY + 25, 736, 38);
      const blob = await canvas.convertToBlob({ type: 'image/jpeg', quality: 0.86 });
      await library.save(blob, { filename: 'SOP-' + record.id + '-' + (i + 1) + '.jpg',
        idempotencyKey: record.id + '-step-' + i + '-frame-' + step.photo });
    } finally { bitmap.close(); }
  }
}
