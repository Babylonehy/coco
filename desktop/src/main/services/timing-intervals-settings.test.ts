import fs from 'fs';
import os from 'os';
import path from 'path';
import TimingIntervalsSettings from './timing-intervals-settings';
import { DEFAULT_TIMING_INTERVALS } from '../../shared/timing-intervals';

describe('TimingIntervalsSettings', () => {
  let directory: string;
  let filePath: string;

  beforeEach(() => {
    directory = fs.mkdtempSync(path.join(os.tmpdir(), 'coco-timing-test-'));
    filePath = path.join(directory, 'timing-intervals-settings.json');
  });

  afterEach(() => {
    fs.rmSync(directory, { recursive: true, force: true });
  });

  it('returns defaults when settings file is missing or corrupted', () => {
    const store = new TimingIntervalsSettings(() => filePath);
    expect(store.read()).toEqual(DEFAULT_TIMING_INTERVALS);

    fs.writeFileSync(filePath, '{not valid json');
    expect(store.read()).toEqual(DEFAULT_TIMING_INTERVALS);

    fs.writeFileSync(
      filePath,
      JSON.stringify({ capture_frame_interval_ms: 10 }),
    );
    expect(store.read()).toEqual(DEFAULT_TIMING_INTERVALS);
  });

  it('validates bounds, applies live, and persists atomically', async () => {
    const store = new TimingIntervalsSettings(() => filePath);
    const apply = jest.fn(async (next) => next);

    const updated = await store.update(
      {
        capture_frame_interval_ms: 400,
        observer_interval_seconds: 1,
        streamer_check_interval_seconds: 15,
      },
      apply,
    );

    expect(apply).toHaveBeenCalledTimes(1);
    expect(updated.capture_frame_interval_ms).toBe(400);
    expect(updated.observer_interval_seconds).toBe(1);
    expect(updated.streamer_check_interval_seconds).toBe(15);
    expect(updated.event_debounce_ms).toBe(
      DEFAULT_TIMING_INTERVALS.event_debounce_ms,
    );
    expect(store.read()).toEqual(updated);
  });

  it('rejects out-of-bounds, non-integer ms, and unknown keys without writing', async () => {
    const store = new TimingIntervalsSettings(() => filePath);
    const apply = jest.fn();

    await expect(
      store.update({ capture_frame_interval_ms: 50 }, apply),
    ).rejects.toThrow(/100 and 5000 ms/);

    await expect(
      store.update({ capture_frame_interval_ms: 200.5 }, apply),
    ).rejects.toThrow(/whole number/);

    await expect(
      store.update({ observer_interval_seconds: 999 }, apply),
    ).rejects.toThrow(/1 and 600 seconds/);

    await expect(
      store.update({ observer_interval_seconds: 0.9 }, apply),
    ).rejects.toThrow(/1 and 600 seconds/);

    await expect(
      store.update({ unknown_interval_ms: 500 }, apply),
    ).rejects.toThrow(/Unknown timing interval/);

    expect(apply).not.toHaveBeenCalled();
    expect(fs.existsSync(filePath)).toBe(false);
  });

  it('does not persist changes when live apply fails', async () => {
    const store = new TimingIntervalsSettings(() => filePath);
    await expect(
      store.update({ capture_frame_interval_ms: 500 }, async () => {
        throw new Error('sensing unreachable');
      }),
    ).rejects.toThrow('sensing unreachable');

    expect(fs.existsSync(filePath)).toBe(false);
    expect(store.read()).toEqual(DEFAULT_TIMING_INTERVALS);
  });

  it('resets persisted intervals back to defaults', async () => {
    const store = new TimingIntervalsSettings(() => filePath);
    await store.update(
      { capture_frame_interval_ms: 500, inactivity_timeout_seconds: 120 },
      async (next) => next,
    );
    expect(store.read().capture_frame_interval_ms).toBe(500);

    const applyReset = jest.fn(async (defaults) => defaults);
    const reset = await store.reset(applyReset);
    expect(applyReset).toHaveBeenCalledWith(DEFAULT_TIMING_INTERVALS);
    expect(reset).toEqual(DEFAULT_TIMING_INTERVALS);
    expect(store.read()).toEqual(DEFAULT_TIMING_INTERVALS);
  });
});
