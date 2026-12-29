import '@testing-library/jest-dom';
import { act, fireEvent, render, screen } from '@testing-library/react';
import SuggestionOverlayView from '../renderer/components/SuggestionOverlayView';
import type {
  ComputedOverlayLayout,
  SuggestionOverlayPayload,
} from '../shared/suggestion-overlay';

const baseLayout: ComputedOverlayLayout = {
  displayId: 1,
  windowBounds: { x: 0, y: 0, width: 1440, height: 900 },
  targetRect: { x: 180, y: 240, width: 260, height: 54 },
  anchor: { x: 310, y: 267 },
  card: { x: 468, y: 180, width: 340, height: 180 },
  connector: {
    from: { x: 440, y: 267 },
    elbow: { x: 454, y: 267 },
    to: { x: 468, y: 267 },
  },
  placement: 'right',
  isFallback: false,
};

const basePayload: SuggestionOverlayPayload = {
  id: 'overlay-1',
  title: 'Fix failing import',
  message:
    'Use the updated helper:\n\n```ts\nimport { parse } from "./parser";\n```',
  copyText: 'import { parse } from "./parser";',
  kind: 'content',
  observationId: 'obs-42',
  status: 'mistake',
  rawObservation: 'User has an unresolved import on line 1.',
};

function mockElectronIpc() {
  const listeners = new Map<string, (...args: unknown[]) => void>();
  const sendMessage = jest.fn();
  const invoke = jest.fn(async () => ({ ok: true }));

  (window as unknown as { electron: unknown }).electron = {
    platform: 'darwin',
    ipcRenderer: {
      sendMessage,
      invoke,
      on: (channel: string, fn: (...args: unknown[]) => void) => {
        listeners.set(channel, fn);
        return () => listeners.delete(channel);
      },
      once: jest.fn(),
    },
  };

  return { listeners, sendMessage, invoke };
}

describe('SuggestionOverlayView', () => {
  it('renders SVG highlight, connector line, and suggestion card on screen', () => {
    const { listeners } = mockElectronIpc();
    render(<SuggestionOverlayView />);

    act(() => {
      listeners.get('suggestion-overlay-show')?.({
        payload: basePayload,
        layout: baseLayout,
      });
    });

    expect(screen.getByTestId('overlay-target-highlight')).toBeInTheDocument();
    expect(screen.getByTestId('overlay-connector')).toBeInTheDocument();
    expect(screen.getByText('Fix failing import')).toBeInTheDocument();
    const card = screen.getByTestId('suggestion-overlay-card');
    expect(card).toHaveStyle({ left: '468px', top: '180px', width: '340px' });
  });

  it('renders gracefully in fallback mode without target highlight or connector', () => {
    const { listeners } = mockElectronIpc();
    render(<SuggestionOverlayView />);

    act(() => {
      listeners.get('suggestion-overlay-show')?.({
        payload: { ...basePayload, target: null },
        layout: {
          ...baseLayout,
          targetRect: null,
          anchor: null,
          connector: null,
          placement: 'fallback',
          isFallback: true,
        },
      });
    });

    expect(
      screen.queryByTestId('overlay-target-highlight'),
    ).not.toBeInTheDocument();
    expect(screen.queryByTestId('overlay-connector')).not.toBeInTheDocument();
    expect(screen.getByTestId('suggestion-overlay-root')).toHaveAttribute(
      'data-fallback',
      'true',
    );
  });

  it('copies directly to clipboard with visual feedback on Copy click', async () => {
    const { listeners, invoke } = mockElectronIpc();
    render(<SuggestionOverlayView />);

    act(() => {
      listeners.get('suggestion-overlay-show')?.({
        payload: basePayload,
        layout: baseLayout,
      });
    });

    const copyBtn = screen.getByRole('button', { name: 'Copy suggestion' });
    await act(async () => {
      fireEvent.click(copyBtn);
    });

    expect(invoke).toHaveBeenCalledWith(
      'suggestion-overlay-copy',
      expect.objectContaining({
        text: 'import { parse } from "./parser";',
        observationId: 'obs-42',
      }),
    );
    expect(
      screen.getByRole('button', { name: 'Copied to clipboard' }),
    ).toHaveTextContent('Copied');
  });

  it('wires thumbs up and thumbs down rating controls to existing IPC handlers', () => {
    const { listeners, sendMessage } = mockElectronIpc();
    render(<SuggestionOverlayView />);

    act(() => {
      listeners.get('suggestion-overlay-show')?.({
        payload: basePayload,
        layout: baseLayout,
      });
    });

    const upBtn = screen.getByRole('button', { name: 'Good suggestion' });
    const downBtn = screen.getByRole('button', { name: 'Not helpful' });

    fireEvent.click(upBtn);
    expect(upBtn).toHaveAttribute('aria-pressed', 'true');
    expect(sendMessage).toHaveBeenCalledWith(
      'activity-support-rated',
      expect.objectContaining({
        observationId: 'obs-42',
        rating: 'up',
      }),
    );
    expect(sendMessage).toHaveBeenCalledWith(
      'training-feedback',
      expect.objectContaining({
        kind: 'thumbs_up',
        previous_kind: null,
        surface: 'overlay',
        observation_id: 'obs-42',
        status: 'mistake',
        text: 'import { parse } from "./parser";',
      }),
    );

    fireEvent.click(downBtn);
    expect(downBtn).toHaveAttribute('aria-pressed', 'true');
    expect(upBtn).toHaveAttribute('aria-pressed', 'false');
    expect(sendMessage).toHaveBeenCalledWith(
      'training-feedback',
      expect.objectContaining({
        kind: 'thumbs_down',
        previous_kind: 'thumbs_up',
        surface: 'overlay',
        observation_id: 'obs-42',
      }),
    );
  });

  it('toggles click-through mouse events on card hover and dismisses cleanly', () => {
    const { listeners, sendMessage } = mockElectronIpc();
    render(<SuggestionOverlayView />);

    act(() => {
      listeners.get('suggestion-overlay-show')?.({
        payload: basePayload,
        layout: baseLayout,
      });
    });

    const card = screen.getByTestId('suggestion-overlay-card');
    fireEvent.mouseEnter(card);
    expect(sendMessage).toHaveBeenCalledWith('suggestion-overlay-pointer', {
      interactive: true,
    });

    fireEvent.mouseLeave(card);
    expect(sendMessage).toHaveBeenCalledWith('suggestion-overlay-pointer', {
      interactive: false,
    });

    fireEvent.click(screen.getByRole('button', { name: 'Dismiss suggestion' }));
    expect(sendMessage).toHaveBeenCalledWith('suggestion-overlay-dismiss');
    expect(sendMessage).toHaveBeenCalledWith(
      'training-feedback',
      expect.objectContaining({
        kind: 'dismiss',
        surface: 'overlay',
        observation_id: 'obs-42',
      }),
    );
  });
});
