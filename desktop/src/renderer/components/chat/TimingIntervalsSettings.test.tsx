import '@testing-library/jest-dom';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import TimingIntervalsSettings from './TimingIntervalsSettings';
import {
  DEFAULT_TIMING_INTERVALS,
  TIMING_INTERVAL_SPECS,
  type TimingIntervals,
} from '../../../shared/timing-intervals';

describe('TimingIntervalsSettings', () => {
  let invoke: jest.Mock;
  let listeners: Record<string, ((...args: unknown[]) => void)[]>;

  beforeEach(() => {
    listeners = {};
    invoke = jest.fn(async (channel: string, payload?: unknown) => {
      if (channel === 'get-timing-intervals') {
        return { success: true, intervals: { ...DEFAULT_TIMING_INTERVALS } };
      }
      if (channel === 'update-timing-intervals') {
        return { success: true, intervals: payload as TimingIntervals };
      }
      if (channel === 'reset-timing-intervals') {
        return { success: true, intervals: { ...DEFAULT_TIMING_INTERVALS } };
      }
      return { success: false };
    });

    Object.defineProperty(window, 'electron', {
      configurable: true,
      value: {
        ipcRenderer: {
          invoke,
          on: jest.fn(
            (channel: string, cb: (...args: unknown[]) => void) => {
              listeners[channel] = listeners[channel] ?? [];
              listeners[channel].push(cb);
              return () => {
                listeners[channel] = (listeners[channel] ?? []).filter(
                  (fn) => fn !== cb,
                );
              };
            },
          ),
        },
      },
    });
  });

  it('loads and renders all timing intervals with labels, units, and bounds', async () => {
    render(<TimingIntervalsSettings />);

    const frameInput = (await screen.findByLabelText(
      'Screen capture frame interval',
    )) as HTMLInputElement;
    await waitFor(() => expect(frameInput).not.toBeDisabled());
    expect(frameInput.value).toBe('200');

    for (const spec of TIMING_INTERVAL_SPECS) {
      expect(screen.getByLabelText(spec.label)).toBeInTheDocument();
    }
    expect(screen.getAllByText('ms').length).toBeGreaterThan(0);
    expect(screen.getAllByText('seconds').length).toBeGreaterThan(0);

    // Save and Reset are disabled when loaded at defaults and clean
    expect(screen.getByRole('button', { name: 'Save intervals' })).toBeDisabled();
    expect(
      screen.getByRole('button', { name: 'Reset to defaults' }),
    ).toBeDisabled();
  });

  it('shows inline validation errors and disables Save for out-of-bounds values', async () => {
    render(<TimingIntervalsSettings />);

    const frameInput = await screen.findByLabelText(
      'Screen capture frame interval',
    );
    await waitFor(() => expect(frameInput).not.toBeDisabled());

    fireEvent.change(frameInput, { target: { value: '50' } });
    expect(frameInput).toHaveAttribute('aria-invalid', 'true');
    expect(
      screen.getByText(/Must be between 100 and 5000 ms/i),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save intervals' })).toBeDisabled();

    // Non-integer ms value is also rejected
    fireEvent.change(frameInput, { target: { value: '200.5' } });
    expect(screen.getByText(/Enter a whole number/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save intervals' })).toBeDisabled();
  });

  it('saves valid interval updates and resets to defaults via IPC', async () => {
    render(<TimingIntervalsSettings />);

    const frameInput = await screen.findByLabelText(
      'Screen capture frame interval',
    );
    const observerInput = screen.getByLabelText('Observer check interval');
    await waitFor(() => expect(frameInput).not.toBeDisabled());

    fireEvent.change(frameInput, { target: { value: '350' } });
    fireEvent.change(observerInput, { target: { value: '30' } });

    const saveButton = screen.getByRole('button', { name: 'Save intervals' });
    expect(saveButton).toBeEnabled();
    fireEvent.click(saveButton);

    await waitFor(() =>
      expect(invoke).toHaveBeenCalledWith('update-timing-intervals', {
        ...DEFAULT_TIMING_INTERVALS,
        capture_frame_interval_ms: 350,
        observer_interval_seconds: 30,
      }),
    );
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Saved and applied live.',
    );

    const resetButton = screen.getByRole('button', {
      name: 'Reset to defaults',
    });
    expect(resetButton).toBeEnabled();
    fireEvent.click(resetButton);

    await waitFor(() =>
      expect(invoke).toHaveBeenCalledWith('reset-timing-intervals'),
    );
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Reset to defaults.',
    );
    expect((frameInput as HTMLInputElement).value).toBe('200');
  });

  it('syncs external timing-intervals-changed IPC broadcasts', async () => {
    render(<TimingIntervalsSettings />);

    const sleepInput = (await screen.findByLabelText(
      'Sensing sleep timeout',
    )) as HTMLInputElement;
    await waitFor(() => expect(sleepInput).not.toBeDisabled());
    expect(sleepInput.value).toBe('300');

    act(() => {
      for (const cb of listeners['timing-intervals-changed'] ?? []) {
        cb({
          success: true,
          intervals: {
            ...DEFAULT_TIMING_INTERVALS,
            sensing_sleep_timeout_seconds: 600,
          },
        });
      }
    });

    await waitFor(() => expect(sleepInput.value).toBe('600'));
  });
});
