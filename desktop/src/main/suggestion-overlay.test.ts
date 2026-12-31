/** @jest-environment node */
import { BrowserWindow } from 'electron';
import createSuggestionOverlay from './suggestion-overlay';
import configureFullscreenCompanionWindow from './services/fullscreen-companion-window';

jest.mock('electron', () => ({
  BrowserWindow: jest.fn(() => {
    const winListeners = new Map<string, Function>();
    const wcListeners = new Map<string, Function>();
    return {
      on: (name: string, fn: Function) => winListeners.set(name, fn),
      listeners: winListeners,
      loadURL: jest.fn(),
      show: jest.fn(),
      showInactive: jest.fn(),
      hide: jest.fn(),
      destroy: jest.fn(),
      setBounds: jest.fn(),
      setIgnoreMouseEvents: jest.fn(),
      isDestroyed: () => false,
      webContents: {
        send: jest.fn(),
        on: (name: string, fn: Function) => wcListeners.set(name, fn),
        listeners: wcListeners,
      },
    };
  }),
  clipboard: {
    writeText: jest.fn(),
  },
  screen: {
    getPrimaryDisplay: () => ({
      id: 1,
      bounds: { x: 0, y: 0, width: 1440, height: 900 },
      workArea: { x: 0, y: 25, width: 1440, height: 835 },
      scaleFactor: 2,
    }),
    getAllDisplays: () => [
      {
        id: 1,
        bounds: { x: 0, y: 0, width: 1440, height: 900 },
        workArea: { x: 0, y: 25, width: 1440, height: 835 },
        scaleFactor: 2,
      },
    ],
  },
}));
jest.mock('electron-log', () => ({ info: jest.fn(), warn: jest.fn() }));
jest.mock('./util', () => ({ resolveHtmlPath: () => 'index.html' }));
jest.mock('./services/fullscreen-companion-window', () => ({
  ...jest.requireActual('./services/fullscreen-companion-window'),
  __esModule: true,
  default: jest.fn(),
}));

function setup() {
  const onHandlers = new Map<string, Function>();
  const invokeHandlers = new Map<string, Function>();
  const writeClipboard = jest.fn();
  const onDismissed = jest.fn();

  const overlay = createSuggestionOverlay({
    ipc: {
      on: (name: string, fn: Function) => {
        onHandlers.set(name, fn);
        return {} as never;
      },
      handle: (name: string, fn: Function) => {
        invokeHandlers.set(name, fn);
      },
      removeAllListeners: jest.fn(),
      removeHandler: jest.fn(),
    },
    preload: () => '/preload.js',
    writeClipboard,
    onDismissed,
  });

  return { overlay, onHandlers, invokeHandlers, writeClipboard, onDismissed };
}

beforeEach(() => jest.clearAllMocks());

describe('createSuggestionOverlay', () => {
  it('ignores delayed ratings and dismissals for a replaced suggestion', () => {
    const { overlay, onHandlers } = setup();
    overlay.showOverlay({ id: 'new', observationId: 'obs-2', title: 'New', message: 'Latest' });
    const win = (BrowserWindow as unknown as jest.Mock).mock.results[0].value;
    overlay.dismissForObservation('obs-1');
    onHandlers.get('suggestion-overlay-dismiss')!({ sender: win.webContents }, { id: 'old' });
    expect(overlay.isVisible()).toBe(true);
    overlay.dismissForObservation('obs-2');
    expect(overlay.isVisible()).toBe(false);
    expect(win.destroy).toHaveBeenCalledTimes(1);
  });

  it('creates a transparent, always-on-top, non-focus-stealing, click-through overlay window', () => {
    const { overlay } = setup();

    overlay.showOverlay({
      title: 'Fix typo',
      message: 'Replace `improt` with `import`.',
      copyText: 'import os',
      target: {
        target_rect: {
          x: 200,
          y: 260,
          width: 240,
          height: 44,
          coordinate_space: 'logical',
        },
      },
    });

    expect(BrowserWindow).toHaveBeenCalledWith(
      expect.objectContaining({
        transparent: true,
        backgroundColor: '#00000000',
        frame: false,
        alwaysOnTop: true,
        hasShadow: false,
        skipTaskbar: true,
        focusable: false,
        acceptFirstMouse: true,
      }),
    );

    const win = (BrowserWindow as unknown as jest.Mock).mock.results[0].value;
    expect(configureFullscreenCompanionWindow).toHaveBeenCalledWith(win);
    expect(win.setIgnoreMouseEvents).toHaveBeenCalledWith(true, {
      forward: true,
    });
    expect(win.loadURL).toHaveBeenCalledWith(
      'index.html?view=suggestion-overlay',
    );

    win.webContents.listeners.get('did-finish-load')();
    expect(win.webContents.send).toHaveBeenCalledWith(
      'suggestion-overlay-show',
      expect.objectContaining({
        payload: expect.objectContaining({ title: 'Fix typo' }),
        layout: expect.objectContaining({ isFallback: false }),
      }),
    );

    win.listeners.get('ready-to-show')();
    expect(win.showInactive).toHaveBeenCalledTimes(1);
    expect(win.show).not.toHaveBeenCalled();
  });

  it('toggles click-through dynamically when pointer enters or leaves the card', () => {
    const { overlay, onHandlers } = setup();
    overlay.showOverlay({ title: 'Tip', message: 'Helpful tip' });
    const win = (BrowserWindow as unknown as jest.Mock).mock.results[0].value;

    const pointerHandler = onHandlers.get('suggestion-overlay-pointer')!;
    pointerHandler({ sender: win.webContents }, { interactive: true });
    expect(win.setIgnoreMouseEvents).toHaveBeenLastCalledWith(false, {
      forward: true,
    });
    expect(overlay.isInteractive()).toBe(true);

    pointerHandler({ sender: win.webContents }, { interactive: false });
    expect(win.setIgnoreMouseEvents).toHaveBeenLastCalledWith(true, {
      forward: true,
    });
    expect(overlay.isInteractive()).toBe(false);
  });

  it('uses the captured display for normalized targets without forwarding image paths', () => {
    const { overlay } = setup();
    const { screen } = jest.requireMock('electron');
    const secondary = {
      id: 57,
      bounds: { x: -1200, y: 0, width: 1200, height: 900 },
      workArea: { x: -1200, y: 0, width: 1200, height: 900 },
      scaleFactor: 2,
    };
    const spy = jest.spyOn(screen, 'getAllDisplays')
      .mockReturnValueOnce([screen.getPrimaryDisplay(), secondary]);
    const image = '/test/2_monitor-display_id-57_index-1_current_reference.jpg';
    const layout = overlay.showOverlay({
      title: 'Tip', message: 'Use this control',
      target: { anchor: { x: 0.25, y: 0.5, normalized: true } },
    }, image);
    const win = (BrowserWindow as unknown as jest.Mock).mock.results[0].value;
    win.webContents.listeners.get('did-finish-load')();
    expect(layout.displayId).toBe(57);
    expect(layout.connector?.from).toEqual({ x: 300, y: 450 });
    expect(JSON.stringify(win.webContents.send.mock.calls)).not.toContain(image);
    spy.mockRestore();
  });

  it('writes directly to system clipboard via suggestion-overlay-copy IPC', () => {
    const { invokeHandlers, writeClipboard } = setup();
    const copyHandler = invokeHandlers.get('suggestion-overlay-copy')!;

    expect(copyHandler({}, { text: 'npm run build' })).toEqual({ ok: true });
    expect(writeClipboard).toHaveBeenCalledWith('npm run build');

    expect(copyHandler({}, { text: '' })).toEqual({ ok: false });
  });

  it('recomputes layout on card resize and cleans up on dismiss', () => {
    const { overlay, onHandlers, onDismissed } = setup();
    overlay.showOverlay({
      title: 'Tip',
      message: 'A longer suggestion card.',
      target: {
        target_rect: {
          x: 100,
          y: 200,
          width: 220,
          height: 50,
          coordinate_space: 'logical',
        },
      },
    });
    const win = (BrowserWindow as unknown as jest.Mock).mock.results[0].value;

    const resizeHandler = onHandlers.get('suggestion-overlay-resize')!;
    resizeHandler({ sender: win.webContents }, { width: 340, height: 260 });
    expect(win.webContents.send).toHaveBeenCalledWith(
      'suggestion-overlay-layout',
      expect.objectContaining({
        layout: expect.objectContaining({
          card: expect.objectContaining({ height: 260 }),
        }),
      }),
    );

    const dismissHandler = onHandlers.get('suggestion-overlay-dismiss')!;
    dismissHandler({ sender: win.webContents });
    expect(win.destroy).toHaveBeenCalledTimes(1);
    expect(overlay.isVisible()).toBe(false);
    expect(onDismissed).toHaveBeenCalledTimes(1);
  });
});
