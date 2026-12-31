import { GRID, makeBackgroundSampler } from './suggestion-background';

const display = { x: -1440, y: 100, width: 1440, height: 840 };

it('prefers quiet areas of either brightness, in display-local coordinates', () => {
  const bitmap = Buffer.alloc(GRID.width * GRID.height * 4);
  for (let i = 0; i < bitmap.length / 4; i += 1) {
    const x = i % GRID.width;
    if (x > 95 || (x > 47 && x % 2)) bitmap.fill(255, i * 4, i * 4 + 4);
  }
  const sample = makeBackgroundSampler(bitmap, display)!;
  const area = { x: 0, y: 50, width: 360, height: 130 };
  expect(sample(area)).toEqual({ light: false, cost: 0 });
  expect(sample({ ...area, x: 500 }).cost).toBe(1);
  expect(sample({ ...area, x: 1080 })).toEqual({ light: true, cost: 0 });
});

it('ignores unexpected bitmap sizes', () => {
  expect(makeBackgroundSampler(Buffer.alloc(12), display)).toBeUndefined();
});
