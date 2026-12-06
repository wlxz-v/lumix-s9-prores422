import * as lumix from './lumix.mjs';

export const brand = 'leica';

// Panasonic-OEM Leica compact/bridge models sharing the Venus Engine UPD format
export const LEICA_MODEL_PATTERNS = [
  /^D-?LUX/i,
  /^V-?LUX/i,
  /^C-?LUX/i,
  /^DIGILUX/i,
  /^LEICA/i,
];

export function isLeicaModelId(modelId) {
  return LEICA_MODEL_PATTERNS.some(re => re.test(modelId));
}

export function detect(buf) {
  if (!lumix.isUpdBuffer(buf)) return false;
  try {
    const info = lumix.parseUpdHeader(buf);
    return isLeicaModelId(info.modelId);
  } catch {
    return false;
  }
}

export function run(cmd, args, opts = {}) {
  return lumix.run(cmd, args, {
    ...opts,
    infoBanner: 'LEICA (PANASONIC OEM) UPD INSPECTOR',
    scanPrefix: 'LEICA',
  });
}
