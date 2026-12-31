import type { RectBox } from '../shared/suggestion-overlay';

// Keep only 12 KiB of luminance until the card has finished reflowing.
export const GRID = { width: 144, height: 84 };

export function makeBackgroundSampler(bitmap: Buffer, bounds: RectBox) {
  const { width, height } = GRID;
  if (bitmap.length !== width * height * 4) return undefined;
  const luma = new Uint8Array(width * height);
  for (let i = 0; i < luma.length; i += 1) {
    const b = i * 4;
    // Electron returns BGRA on macOS.
    luma[i] = bitmap[b] * 0.07 + bitmap[b + 1] * 0.72 + bitmap[b + 2] * 0.21;
  }

  return (card: RectBox) => {
    const sx = width / bounds.width;
    const sy = height / bounds.height;
    const left = Math.max(0, Math.floor(card.x * sx));
    const top = Math.max(0, Math.floor(card.y * sy));
    const right = Math.min(width, Math.ceil((card.x + card.width) * sx));
    const bottom = Math.min(height, Math.ceil((card.y + card.height) * sy));
    let bright = 0;
    let count = 0;
    let edges = 0;
    for (let y = top; y < bottom; y += 1) {
      for (let x = left; x < right; x += 1) {
        const i = y * width + x;
        if (luma[i] > 128) bright += 1;
        if (x > left) edges += Math.abs(luma[i] - luma[i - 1]);
        if (y > top) edges += Math.abs(luma[i] - luma[i - width]);
        count += 1;
      }
    }
    return {
      light: count ? bright > count / 2 : undefined,
      cost: count ? Math.min(1, edges / (count * 40)) : 0,
    };
  };
}
