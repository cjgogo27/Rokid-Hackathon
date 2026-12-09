// 留空即可在眼镜独立演练。手机联动时填写 HTTPS 地址（含服务启动时给出的配对路径）。
export const BRIDGE_URL = '';

export const TARGETS = [
  { label: '110', name: '公安报警' },
  { label: '119', name: '火警' },
  { label: '120', name: '医疗急救' },
];

export const SCAN_MS = 2400;
export const CONFIRM_MS = 8000;
export const SECOND_NOD_GAP_MS = 1100;

// 仅限备用陀螺仪。轴向可根据检测页的峰值调整。
export const GYRO = { nodAxis: 'x', shakeAxis: 'y', nodDps: 55, shakeDps: 70 };
