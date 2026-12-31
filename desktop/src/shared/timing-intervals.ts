export type TimingUnit = 'ms' | 'seconds';

export type TimingIntervalGroup = 'capture' | 'input' | 'inactivity';

export interface TimingIntervals {
  capture_frame_interval_ms: number;
  observer_interval_seconds: number;
  streamer_check_interval_seconds: number;
  monitor_refresh_interval_ms: number;
  screen_history_interval_seconds: number;
  event_debounce_ms: number;
  keyboard_session_timeout_ms: number;
  scroll_debounce_ms: number;
  inactivity_timeout_seconds: number;
  sensing_sleep_timeout_seconds: number;
}

export type TimingIntervalKey = keyof TimingIntervals;

export interface TimingIntervalSpec {
  key: TimingIntervalKey;
  label: string;
  description: string;
  group: TimingIntervalGroup;
  unit: TimingUnit;
  default: number;
  min_value: number;
  max_value: number;
  step: number;
  integer?: boolean;
}

export const TIMING_INTERVAL_SPECS: readonly TimingIntervalSpec[] = [
  {
    key: 'capture_frame_interval_ms',
    label: 'Screen capture frame interval',
    description:
      'Minimum time between background screen frame grabs (200 ms = 5 FPS).',
    group: 'capture',
    unit: 'ms',
    default: 200,
    min_value: 100,
    max_value: 5000,
    step: 50,
    integer: true,
  },
  {
    key: 'observer_interval_seconds',
    label: 'Observer check interval',
    description:
      'How often Coco runs time-driven screen observation while you are active.',
    group: 'capture',
    unit: 'seconds',
    default: 60,
    min_value: 1,
    max_value: 600,
    step: 1,
  },
  {
    key: 'streamer_check_interval_seconds',
    label: 'Streamer segmentation interval',
    description:
      'How often buffered actions are checked and segmented in the background.',
    group: 'capture',
    unit: 'seconds',
    default: 20,
    min_value: 2,
    max_value: 300,
    step: 1,
  },
  {
    key: 'monitor_refresh_interval_ms',
    label: 'Display topology poll interval',
    description:
      'How often Coco checks for connected, removed, or rearranged displays.',
    group: 'capture',
    unit: 'ms',
    default: 2000,
    min_value: 500,
    max_value: 30000,
    step: 500,
    integer: true,
  },
  {
    key: 'screen_history_interval_seconds',
    label: 'Screenshot history sampling interval',
    description:
      'How often frames are sampled for searchable local screenshot history.',
    group: 'capture',
    unit: 'seconds',
    default: 5,
    min_value: 1,
    max_value: 300,
    step: 1,
  },
  {
    key: 'event_debounce_ms',
    label: 'Click event debounce',
    description:
      'Delay after a click before capturing the post-action screenshot.',
    group: 'input',
    unit: 'ms',
    default: 2000,
    min_value: 100,
    max_value: 10000,
    step: 100,
    integer: true,
  },
  {
    key: 'keyboard_session_timeout_ms',
    label: 'Keyboard session timeout',
    description:
      'Typing pause before finalizing a grouped keyboard capture session.',
    group: 'input',
    unit: 'ms',
    default: 2000,
    min_value: 250,
    max_value: 30000,
    step: 250,
    integer: true,
  },
  {
    key: 'scroll_debounce_ms',
    label: 'Scroll event debounce',
    description: 'Minimum time between recorded scroll events to avoid noise.',
    group: 'input',
    unit: 'ms',
    default: 500,
    min_value: 100,
    max_value: 5000,
    step: 50,
    integer: true,
  },
  {
    key: 'inactivity_timeout_seconds',
    label: 'Inactivity pause timeout',
    description: 'Time without input before Coco treats the user as paused.',
    group: 'inactivity',
    unit: 'seconds',
    default: 60,
    min_value: 10,
    max_value: 1800,
    step: 5,
  },
  {
    key: 'sensing_sleep_timeout_seconds',
    label: 'Sensing sleep timeout',
    description:
      'System idle duration before suspending background screen capture.',
    group: 'inactivity',
    unit: 'seconds',
    default: 300,
    min_value: 30,
    max_value: 3600,
    step: 30,
  },
];

export const TIMING_INTERVAL_GROUPS: readonly {
  id: TimingIntervalGroup;
  title: string;
}[] = [
  { id: 'capture', title: 'Capture & observation' },
  { id: 'input', title: 'Input & debounce' },
  { id: 'inactivity', title: 'Inactivity & sleep' },
];

export const DEFAULT_TIMING_INTERVALS: TimingIntervals = {
  capture_frame_interval_ms: 200,
  observer_interval_seconds: 60,
  streamer_check_interval_seconds: 20,
  monitor_refresh_interval_ms: 2000,
  screen_history_interval_seconds: 5,
  event_debounce_ms: 2000,
  keyboard_session_timeout_ms: 2000,
  scroll_debounce_ms: 500,
  inactivity_timeout_seconds: 60,
  sensing_sleep_timeout_seconds: 300,
};

const SPEC_BY_KEY: Record<TimingIntervalKey, TimingIntervalSpec> =
  TIMING_INTERVAL_SPECS.reduce(
    (acc, spec) => {
      acc[spec.key] = spec;
      return acc;
    },
    {} as Record<TimingIntervalKey, TimingIntervalSpec>,
  );

export function validateTimingIntervalValue(
  key: TimingIntervalKey,
  value: unknown,
): string | null {
  const spec = SPEC_BY_KEY[key];
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return `Enter a valid number (${spec.min_value}–${spec.max_value} ${spec.unit}).`;
  }
  if (spec.integer && !Number.isInteger(value)) {
    return `Enter a whole number (${spec.min_value}–${spec.max_value} ${spec.unit}).`;
  }
  if (value < spec.min_value || value > spec.max_value) {
    return `Must be between ${spec.min_value} and ${spec.max_value} ${spec.unit}.`;
  }
  return null;
}

export function validateTimingIntervals(
  candidate: Record<string, unknown>,
  { partial = false }: { partial?: boolean } = {},
): {
  valid: boolean;
  errors: Partial<Record<TimingIntervalKey, string>>;
  unknownKeys: string[];
} {
  const errors: Partial<Record<TimingIntervalKey, string>> = {};
  const unknownKeys: string[] = [];

  for (const key of Object.keys(candidate)) {
    if (!(key in SPEC_BY_KEY)) {
      unknownKeys.push(key);
    }
  }

  for (const spec of TIMING_INTERVAL_SPECS) {
    const raw = candidate[spec.key];
    if (raw === undefined) {
      if (!partial) {
        errors[spec.key] =
          `Enter a valid number (${spec.min_value}–${spec.max_value} ${spec.unit}).`;
      }
      continue;
    }
    const err = validateTimingIntervalValue(spec.key, raw);
    if (err) {
      errors[spec.key] = err;
    }
  }

  return {
    valid: unknownKeys.length === 0 && Object.keys(errors).length === 0,
    errors,
    unknownKeys,
  };
}

export function areTimingIntervalsEqual(
  a: TimingIntervals,
  b: TimingIntervals,
): boolean {
  return TIMING_INTERVAL_SPECS.every((spec) => a[spec.key] === b[spec.key]);
}
