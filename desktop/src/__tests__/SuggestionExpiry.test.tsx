import '@testing-library/jest-dom';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from '@testing-library/react';
import NotificationView from '../renderer/components/NotificationView';
import SuggestionOverlayView from '../renderer/components/SuggestionOverlayView';

const layout = {
  displayId: 1,
  windowBounds: { x: 0, y: 0, width: 1440, height: 900 },
  card: { x: 468, y: 180, width: 340, height: 180 },
  connector: null,
  placement: 'fallback',
  isFallback: true,
};

const suggest = {
  title: 'Try a smaller input',
  kind: 'content',
  body: 'A minimal example can help isolate the problem.',
};

let listeners: Map<string, (value: unknown) => void>;
let sendMessage: jest.Mock;

function publish(channel: string, value: unknown) {
  act(() => listeners.get(channel)!(value));
}

function showOverlay(id: string, keepOpen = false) {
  publish('suggestion-overlay-show', {
    layout,
    payload: { id, title: id, message: suggest.body, keepOpen },
  });
}

function advance(ms: number) {
  act(() => jest.advanceTimersByTime(ms));
}

beforeEach(() => {
  jest.useFakeTimers();
  listeners = new Map();
  sendMessage = jest.fn();
  Object.defineProperty(window, 'electron', {
    configurable: true,
    value: {
      ipcRenderer: {
        sendMessage,
        on: (channel: string, handler: (value: unknown) => void) => {
          listeners.set(channel, handler);
          return () => listeners.delete(channel);
        },
      },
    },
  });
  jest.spyOn(window, 'close').mockImplementation(() => {});
});

afterEach(() => {
  cleanup();
  document.getSelection()?.removeAllRanges();
  Reflect.deleteProperty(window, 'electron');
  jest.restoreAllMocks();
  jest.useRealTimers();
});

it('closes an untouched overlay after 20s without reporting feedback', () => {
  render(<SuggestionOverlayView />);
  showOverlay('An automatic hint');
  advance(19_999);
  expect(screen.getByRole('dialog')).toBeVisible();
  publish('suggestion-overlay-layout', {
    layout: { ...layout, card: { ...layout.card, x: 200 } },
  });
  advance(1);
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(sendMessage).toHaveBeenCalledWith('suggestion-overlay-dismiss', {
    id: 'An automatic hint',
  });
  expect(
    sendMessage.mock.calls.some(([channel]) => channel === 'training-feedback'),
  ).toBe(false);
});

it('pauses while hovered or selected and leaves time to finish reading', () => {
  render(<SuggestionOverlayView />);
  showOverlay('Read me');
  advance(19_000);
  const dialog = screen.getByRole('dialog');
  fireEvent.mouseEnter(dialog);
  advance(60_000);

  const range = document.createRange();
  range.selectNodeContents(screen.getByText(suggest.body));
  document.getSelection()!.addRange(range);
  fireEvent(document, new Event('selectionchange'));
  fireEvent.mouseLeave(dialog);
  advance(60_000);
  expect(dialog).toBeVisible();

  document.getSelection()!.removeAllRanges();
  fireEvent(document, new Event('selectionchange'));
  advance(4_999);
  expect(dialog).toBeVisible();
  advance(1);
  expect(dialog).not.toBeInTheDocument();
});

it('drops the previous expiry on a replacement and preserves a pinned overlay', () => {
  const { unmount } = render(<SuggestionOverlayView />);
  showOverlay('First');
  advance(19_999);
  showOverlay('Second');
  advance(1);
  expect(screen.getByRole('dialog', { name: 'Second' })).toBeVisible();
  showOverlay('Pinned', true);
  advance(60_000);
  expect(screen.getByRole('dialog', { name: 'Pinned' })).toBeVisible();
  showOverlay('Third');
  unmount();
  advance(60_000);
  expect(
    sendMessage.mock.calls.some(
      ([channel]) => channel === 'suggestion-overlay-dismiss',
    ),
  ).toBe(false);
});

it('silently closes a passive notification and preserves one opened by the user', () => {
  render(<NotificationView />);
  const packet = {
    message: suggest.title,
    notifType: 'proactive-suggestion',
    actionLabel: 'Reveal full suggestion',
    observationId: 'obs-1',
    suggestion: suggest,
  };
  publish('notification', packet);
  advance(20_000);
  expect(window.close).toHaveBeenCalledTimes(1);
  expect(
    sendMessage.mock.calls.some(([channel]) => channel === 'training-feedback'),
  ).toBe(false);

  publish('notification', packet);
  fireEvent.click(
    screen.getByRole('button', { name: /reveal full suggestion/i }),
  );
  advance(60_000);
  expect(screen.getByText(suggest.body)).toBeVisible();
  expect(window.close).toHaveBeenCalledTimes(1);
});
