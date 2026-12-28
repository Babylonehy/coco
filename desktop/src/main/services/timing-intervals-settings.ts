import fs from 'fs';
import path from 'path';
import {
  DEFAULT_TIMING_INTERVALS,
  TIMING_INTERVAL_SPECS,
  validateTimingIntervals,
  type TimingIntervals,
} from '../../shared/timing-intervals';

export default class TimingIntervalsSettings {
  private pending = Promise.resolve();

  constructor(private readonly settingsPath: () => string) {}

  getPath(): string {
    return this.settingsPath();
  }

  read(): TimingIntervals {
    try {
      const raw = JSON.parse(fs.readFileSync(this.settingsPath(), 'utf8'));
      if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
        return { ...DEFAULT_TIMING_INTERVALS };
      }
      const merged: TimingIntervals = { ...DEFAULT_TIMING_INTERVALS };
      for (const spec of TIMING_INTERVAL_SPECS) {
        if (spec.key in raw) {
          merged[spec.key] = raw[spec.key];
        }
      }
      const check = validateTimingIntervals(
        merged as unknown as Record<string, unknown>,
      );
      if (!check.valid) {
        return { ...DEFAULT_TIMING_INTERVALS };
      }
      return merged;
    } catch {
      return { ...DEFAULT_TIMING_INTERVALS };
    }
  }

  private writeAtomic(intervals: TimingIntervals): void {
    const file = this.settingsPath();
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(`${file}.tmp`, `${JSON.stringify(intervals, null, 2)}\n`, {
      mode: 0o600,
    });
    fs.renameSync(`${file}.tmp`, file);
  }

  update(
    partial: Record<string, unknown>,
    apply: (next: TimingIntervals) => Promise<TimingIntervals | void>,
  ): Promise<TimingIntervals> {
    const run = this.pending.then(async () => {
      if (!partial || typeof partial !== 'object' || Array.isArray(partial)) {
        throw new Error('Timing interval update must be an object.');
      }
      const check = validateTimingIntervals(partial, { partial: true });
      if (!check.valid) {
        const firstError =
          Object.values(check.errors)[0] ||
          `Unknown timing interval setting: ${check.unknownKeys[0]}`;
        throw new Error(firstError);
      }
      const current = this.read();
      const merged: TimingIntervals = {
        ...current,
        ...(partial as Partial<TimingIntervals>),
      };
      const applied = await apply(merged);
      const finalValue = applied ?? merged;
      this.writeAtomic(finalValue);
      return finalValue;
    });
    this.pending = run.then(
      () => {},
      () => {},
    );
    return run;
  }

  reset(
    apply: (defaults: TimingIntervals) => Promise<TimingIntervals | void>,
  ): Promise<TimingIntervals> {
    const run = this.pending.then(async () => {
      const defaults: TimingIntervals = { ...DEFAULT_TIMING_INTERVALS };
      const applied = await apply(defaults);
      const finalValue = applied ?? defaults;
      this.writeAtomic(finalValue);
      return finalValue;
    });
    this.pending = run.then(
      () => {},
      () => {},
    );
    return run;
  }
}
