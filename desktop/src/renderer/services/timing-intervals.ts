import { useCallback, useEffect, useRef, useState } from 'react';
import type { TimingIntervals } from '../../shared/timing-intervals';

interface TimingIntervalsResult {
  success: boolean;
  intervals?: TimingIntervals;
  error?: string;
}

export default function useTimingIntervals() {
  const [intervals, setIntervals] = useState<TimingIntervals | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    let changed = false;

    const apply = (value: unknown) => {
      const result = value as TimingIntervalsResult | undefined;
      if (!mounted.current) return;
      if (result?.success && result.intervals) {
        setIntervals(result.intervals);
        setError('');
      } else {
        setError(result?.error || 'Timing interval settings are unavailable.');
      }
      setLoading(false);
    };

    const remove = window.electron?.ipcRenderer.on?.(
      'timing-intervals-changed',
      (value) => {
        changed = true;
        apply(value);
      },
    );

    window.electron?.ipcRenderer
      .invoke('get-timing-intervals')
      .then((value) => {
        if (!changed) apply(value);
      })
      .catch(() => apply(undefined));

    return () => {
      mounted.current = false;
      remove?.();
    };
  }, []);

  const save = useCallback(
    async (next: TimingIntervals): Promise<boolean> => {
      if (saving) return false;
      setSaving(true);
      setError('');
      try {
        const result = (await window.electron.ipcRenderer.invoke(
          'update-timing-intervals',
          next,
        )) as TimingIntervalsResult;
        if (!result?.success || !result.intervals) {
          throw new Error(
            result?.error || 'Timing intervals could not be saved.',
          );
        }
        if (mounted.current) {
          setIntervals(result.intervals);
        }
        return true;
      } catch (err) {
        if (mounted.current) setError((err as Error).message);
        return false;
      } finally {
        if (mounted.current) setSaving(false);
      }
    },
    [saving],
  );

  const reset = useCallback(async (): Promise<boolean> => {
    if (saving) return false;
    setSaving(true);
    setError('');
    try {
      const result = (await window.electron.ipcRenderer.invoke(
        'reset-timing-intervals',
      )) as TimingIntervalsResult;
      if (!result?.success || !result.intervals) {
        throw new Error(
          result?.error || 'Timing intervals could not be reset.',
        );
      }
      if (mounted.current) {
        setIntervals(result.intervals);
      }
      return true;
    } catch (err) {
      if (mounted.current) setError((err as Error).message);
      return false;
    } finally {
      if (mounted.current) setSaving(false);
    }
  }, [saving]);

  return { intervals, loading, saving, error, save, reset };
}
