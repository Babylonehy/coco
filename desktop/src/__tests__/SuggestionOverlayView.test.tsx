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
  it('points from the suggestion to the target without framing it', () => {
    const { listeners } = mockElectronIpc();
    render(<SuggestionOverlayView />);

    act(() => {
      listeners.get('suggestion-overlay-show')?.({
        payload: basePayload,
        layout: baseLayout,
      });
    });

    const root = screen.getByTestId('suggestion-overlay-root');
    const arrow = screen.getByTestId('overlay-connector');
    expect(arrow).toHaveAttribute('aria-hidden', 'true');
    expect(arrow.querySelector('rect, circle')).toBeNull();
    expect(arrow.querySelector('polyline')).toHaveAttribute(
      'points',
      '468,267 454,267 440,267',
    );
    expect(arrow.querySelector('polyline')).toHaveAttribute(
      'marker-end',
      'url(#suggestion-arrow-tip)',
    );
    expect(arrow.querySelector('marker')).toHaveAttribute('orient', 'auto');
    expect(root.querySelector('.suggestion-overlay-brand-dot')).toBeNull();
    expect(screen.getByText('Fix failing import')).toBeInTheDocument();
    const card = screen.getByTestId('suggestion-overlay-card');
    expect(card).toHaveStyle({ left: '468px', top: '180px', width: '340px' });
    expect(card).toHaveClass('floating-suggestion');
    const backdrop = card.querySelector('.suggestion-backdrop');
    expect(backdrop).toHaveAttribute('aria-hidden', 'true');
    expect(backdrop).toBeEmptyDOMElement();
    expect(arrow.querySelector('.suggestion-backdrop')).toBeNull();
    act(() => {
      listeners.get('suggestion-overlay-show')?.({
        payload: { ...basePayload, message: 'Inline text\n\n---\n\n![image](example.png)' },
        layout: {
          ...baseLayout,
          targetRect: null,
          connector: { from: baseLayout.anchor!, to: { x: 462, y: 270 } },
        },
      });
    });
    expect(screen.getByText('Inline text')).toBeInTheDocument();
    expect(root.querySelector('hr, img')).toBeNull();
    expect(screen.getByTestId('overlay-connector').querySelector('polyline'))
      .toHaveAttribute('points', '462,270 310,267');
  });

  it('aligns the arrow and text to a display above a constrained panel origin', () => {
    const { listeners } = mockElectronIpc();
    render(<SuggestionOverlayView />);
    act(() => {
      listeners.get('suggestion-overlay-show')?.({
        payload: basePayload,
        layout: {
          ...baseLayout,
          windowBounds: { ...baseLayout.windowBounds, y: -30 },
        },
      });
    });
    expect(screen.getByTestId('suggestion-overlay-root')).toHaveStyle({
      transform: 'translate(0px, -30px)',
    });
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
    ).toHaveAttribute('data-action', 'copied');
    expect(copyBtn.textContent).toBe('');
  });

  it('places icon-only copy in the header and chat at the end of the footer', () => {
    const { listeners, sendMessage } = mockElectronIpc();
    render(<SuggestionOverlayView />);
    const suggestion = { kind: 'content', title: basePayload.title, copyText: basePayload.copyText };
    act(() => listeners.get('suggestion-overlay-show')?.({
      payload: { ...basePayload, suggestion }, layout: baseLayout,
    }));
    const copy = screen.getByRole('button', { name: 'Copy suggestion' });
    const chat = screen.getByRole('button', { name: 'Chat with Coco' });
    expect(copy.closest('.suggestion-overlay-header')).not.toBeNull();
    expect(chat.closest('.suggestion-overlay-footer')).not.toBeNull();
    for (const icon of [copy, chat]) {
      expect(icon.nextElementSibling).toBeNull();
      expect(icon.textContent).toBe('');
      expect(icon.querySelector('svg')).not.toBeNull();
    }
    fireEvent.click(chat);
    expect(sendMessage).toHaveBeenCalledWith('chat-about-suggestion', expect.objectContaining({ execute: false }));
  });

  it.each([
    ['up', 'Good suggestion'],
    ['down', 'Not helpful'],
  ] as const)('closes immediately after thumbs %s without a dismiss rating', (rating, name) => {
    const { listeners, sendMessage } = mockElectronIpc();
    render(<SuggestionOverlayView />);
    const show = () => act(() => {
      listeners.get('suggestion-overlay-show')?.({ payload: basePayload, layout: baseLayout });
    });
    show();
    fireEvent.click(screen.getByRole('button', { name }));
    expect(screen.queryByRole('button', { name })).toBeNull();
    expect(sendMessage).toHaveBeenCalledWith('activity-support-rated',
      expect.objectContaining({ observationId: 'obs-42', rating, surface: 'overlay' }));
    expect(sendMessage).toHaveBeenCalledWith('training-feedback',
      expect.objectContaining({
        kind: `thumbs_${rating}`, previous_kind: null, surface: 'overlay',
        observation_id: 'obs-42', status: 'mistake',
        text: 'import { parse } from "./parser";',
      }));
    expect(sendMessage.mock.calls.filter(([key]) => key === 'training-feedback')).toHaveLength(1);
    expect(sendMessage).toHaveBeenCalledWith('suggestion-overlay-dismiss', { id: basePayload.id });
    show();
    expect(screen.getByRole('button', { name })).toBeInTheDocument();
  });

  it('toggles click-through over controls and dismisses cleanly', () => {
    const { listeners, sendMessage } = mockElectronIpc();
    render(<SuggestionOverlayView />);

    act(() => {
      listeners.get('suggestion-overlay-show')?.({
        payload: basePayload,
        layout: baseLayout,
      });
    });

    const button = screen.getByRole('button', { name: 'Copy suggestion' });
    fireEvent.mouseEnter(button);
    expect(sendMessage).toHaveBeenCalledWith('suggestion-overlay-pointer', {
      interactive: true,
    });

    fireEvent.mouseLeave(button);
    expect(sendMessage).toHaveBeenCalledWith('suggestion-overlay-pointer', {
      interactive: false,
    });

    fireEvent.click(screen.getByRole('button', { name: 'Dismiss suggestion' }));
    expect(sendMessage).toHaveBeenCalledWith('suggestion-overlay-dismiss', { id: basePayload.id });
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
