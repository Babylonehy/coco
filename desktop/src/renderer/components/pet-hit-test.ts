export type AlphaMask = { width: number; height: number; alpha: Uint8Array };

/** Map viewport coordinates through object-fit: contain and CSS scaling. */
export function hitsPet(
  mask: AlphaMask,
  rect: { left: number; top: number; width: number; height: number },
  x: number,
  y: number,
): boolean {
  const scale = Math.min(rect.width / mask.width, rect.height / mask.height);
  if (scale <= 0) return false;
  const px = Math.floor(
    (x - rect.left - (rect.width - mask.width * scale) / 2) / scale,
  );
  const py = Math.floor(
    (y - rect.top - (rect.height - mask.height * scale) / 2) / scale,
  );
  return (
    px >= 0 &&
    py >= 0 &&
    px < mask.width &&
    py < mask.height &&
    mask.alpha[py * mask.width + px] >= 16
  );
}

const masks = new Map<string, AlphaMask>();
// The pet occupies at most 180 CSS pixels. Bound both the readback buffer
// and the number of masks, including when development assets change URLs.
const MASK_EDGE = 256;
const MASK_LIMIT = 16;

export function imageMask(img: HTMLImageElement): AlphaMask | undefined {
  if (!img.complete || !img.naturalWidth || !img.naturalHeight) return undefined;
  const key = img.currentSrc || img.src;
  const cached = masks.get(key);
  if (cached) return cached;
  const canvas = document.createElement('canvas');
  const scale = Math.min(1, MASK_EDGE / Math.max(img.naturalWidth, img.naturalHeight));
  canvas.width = Math.max(1, Math.round(img.naturalWidth * scale));
  canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  if (!ctx) return undefined;
  ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
  const { data } = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const alpha = new Uint8Array(canvas.width * canvas.height);
  for (let i = 0; i < alpha.length; i += 1) alpha[i] = data[i * 4 + 3];
  const mask = { width: canvas.width, height: canvas.height, alpha };
  canvas.width = 0;
  canvas.height = 0;
  if (masks.size >= MASK_LIMIT) {
    const oldest = masks.keys().next().value;
    if (oldest !== undefined) masks.delete(oldest);
  }
  masks.set(key, mask);
  return mask;
}
