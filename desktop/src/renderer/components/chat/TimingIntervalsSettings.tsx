import { useEffect, useMemo, useState } from 'react';
import {
  areTimingIntervalsEqual,
  DEFAULT_TIMING_INTERVALS,
  TIMING_INTERVAL_GROUPS,
  TIMING_INTERVAL_SPECS,
  validateTimingIntervalValue,
  type TimingIntervalKey,
  type TimingIntervals,
} from '../../../shared/timing-intervals';
import useTimingIntervals from '../../services/timing-intervals';
import './Settings.css';

type DraftMap = Record<TimingIntervalKey, string>;

function toDraftMap(intervals: TimingIntervals): DraftMap {
  const draft = {} as DraftMap;
  for (const spec of TIMING_INTERVAL_SPECS) {
    draft[spec.key] = String(intervals[spec.key]);
  }
  return draft;
}

function parseDraft(draft: DraftMap): {
  parsed: Partial<TimingIntervals>;
  errors: Partial<Record<TimingIntervalKey, string>>;
} {
  const parsed: Partial<TimingIntervals> = {};
  const errors: Partial<Record<TimingIntervalKey, string>> = {};
  for (const spec of TIMING_INTERVAL_SPECS) {
    const raw = draft[spec.key]?.trim() ?? '';
    if (!raw) {
      errors[spec.key] =
        `Enter a value between ${spec.min_value} and ${spec.max_value} ${spec.unit}.`;
      continue;
    }
    const numeric = Number(raw);
    const validationError = validateTimingIntervalValue(spec.key, numeric);
    if (validationError) {
      errors[spec.key] = validationError;
    } else {
      parsed[spec.key] = numeric;
    }
  }
  return { parsed, errors };
}

export default function TimingIntervalsSettings() {
  const { intervals, loading, saving, error, save, reset } =
    useTimingIntervals();
  const [draft, setDraft] = useState<DraftMap>(() =>
    toDraftMap(DEFAULT_TIMING_INTERVALS),
  );
  const [statusMessage, setStatusMessage] = useState('');

  useEffect(() => {
    if (intervals) {
      setDraft(toDraftMap(intervals));
    }
  }, [intervals]);

  const { parsed, errors } = useMemo(() => parseDraft(draft), [draft]);
  const hasValidationErrors = Object.keys(errors).length > 0;

  const isDirty = useMemo(() => {
    if (!intervals) return false;
    return TIMING_INTERVAL_SPECS.some(
      (spec) => draft[spec.key].trim() !== String(intervals[spec.key]),
    );
  }, [draft, intervals]);

  const isAtDefaults = useMemo(() => {
    if (!intervals) return true;
    return (
      !isDirty && areTimingIntervalsEqual(intervals, DEFAULT_TIMING_INTERVALS)
    );
  }, [intervals, isDirty]);

  async function handleSave() {
    if (hasValidationErrors || !intervals) return;
    setStatusMessage('');
    const next = parsed as TimingIntervals;
    const ok = await save(next);
    if (ok) {
      setStatusMessage('Saved and applied live.');
    }
  }

  async function handleReset() {
    setStatusMessage('');
    const ok = await reset();
    if (ok) {
      setDraft(toDraftMap(DEFAULT_TIMING_INTERVALS));
      setStatusMessage('Reset to defaults.');
    }
  }

  return (
    <section
      className="workspace-settings-section timing-intervals-settings"
      aria-labelledby="timing-intervals-heading"
    >
      <div className="timing-intervals-header">
        <h2 id="timing-intervals-heading" className="settings-heading">
          Timing intervals
        </h2>
        <p className="settings-note">
          Control how frequently Coco captures frames, runs observations,
          debounces input, and pauses during inactivity. Changes apply live
          without interrupting active sessions.
        </p>
      </div>

      <div className="timing-intervals-groups">
        {TIMING_INTERVAL_GROUPS.map((group) => {
          const specs = TIMING_INTERVAL_SPECS.filter(
            (spec) => spec.group === group.id,
          );
          return (
            <div key={group.id} className="timing-group">
              <h3 className="timing-group-title">{group.title}</h3>
              <div className="timing-group-list">
                {specs.map((spec) => {
                  const inputId = `timing-interval-${spec.key}`;
                  const hintId = `${inputId}-hint`;
                  const errorId = `${inputId}-error`;
                  const fieldError = errors[spec.key];
                  return (
                    <div key={spec.key} className="timing-row">
                      <div className="timing-row-copy">
                        <label htmlFor={inputId} className="timing-row-label">
                          {spec.label}
                        </label>
                        <p className="timing-row-description">
                          {spec.description}
                        </p>
                        <span id={hintId} className="timing-row-bounds">
                          Range: {spec.min_value}–{spec.max_value} {spec.unit} ·
                          Default: {spec.default} {spec.unit}
                        </span>
                      </div>
                      <div className="timing-row-control">
                        <div
                          className={`timing-input-wrap${fieldError ? ' timing-input-wrap--invalid' : ''}`}
                        >
                          <input
                            id={inputId}
                            type="number"
                            className={`timing-input${fieldError ? ' timing-input--invalid' : ''}`}
                            value={draft[spec.key]}
                            min={spec.min_value}
                            max={spec.max_value}
                            step={spec.step}
                            disabled={loading || saving}
                            aria-invalid={fieldError ? true : undefined}
                            aria-describedby={
                              fieldError ? `${hintId} ${errorId}` : hintId
                            }
                            onChange={(event) => {
                              const nextValue = event.target.value;
                              setDraft((prev) => ({
                                ...prev,
                                [spec.key]: nextValue,
                              }));
                              setStatusMessage('');
                            }}
                          />
                          <span className="timing-unit">{spec.unit}</span>
                        </div>
                        {fieldError && (
                          <p
                            id={errorId}
                            role="alert"
                            className="settings-error timing-field-error"
                          >
                            {fieldError}
                          </p>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>

      <div className="timing-actions">
        <button
          type="button"
          className="coco-button coco-button--primary"
          disabled={loading || saving || !isDirty || hasValidationErrors}
          onClick={() => void handleSave()}
        >
          {saving ? 'Saving…' : 'Save intervals'}
        </button>
        <button
          type="button"
          className="coco-button"
          disabled={loading || saving || isAtDefaults}
          onClick={() => void handleReset()}
        >
          Reset to defaults
        </button>
        {statusMessage && (
          <span role="status" className="settings-note timing-status">
            {statusMessage}
          </span>
        )}
        {error && (
          <p role="alert" className="settings-error timing-status">
            {error}
          </p>
        )}
      </div>
    </section>
  );
}
