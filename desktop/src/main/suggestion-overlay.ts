import { BrowserWindow, clipboard, nativeImage, screen } from 'electron';
import type { Display, IpcMain } from 'electron';
import { randomUUID } from 'crypto';
import fs from 'fs';
import path from 'path';
import log from 'electron-log';
import { GRID, makeBackgroundSampler } from './suggestion-background';
import type { OverlayLayoutOptions } from './suggestion-overlay-layout';
import { resolveHtmlPath } from './util';
import attachSuggestionBackdrop from './services/suggestion-backdrop';
import configureFullscreenCompanionWindow, {
  fullscreenCompanionOptions,
} from './services/fullscreen-companion-window';
import {
  computeOverlayLayout,
  DEFAULT_OVERLAY_CARD_HEIGHT,
  DEFAULT_OVERLAY_CARD_WIDTH,
} from './suggestion-overlay-layout';
import type {
  ComputedOverlayLayout,
  DisplayInfo,
  SuggestionOverlayPayload,
} from '../shared/suggestion-overlay';

export interface SuggestionOverlayDeps {
  ipc: Pick<IpcMain, 'on' | 'handle' | 'removeAllListeners' | 'removeHandler'>;
  preload: () => string;
  writeClipboard?: (text: string) => void;
  getAllDisplays?: () => DisplayInfo[];
  getPrimaryDisplay?: () => DisplayInfo;
  onDismissed?: (payload: SuggestionOverlayPayload | null) => void;
}

function toDisplayInfo(display: Display): DisplayInfo {
  return {
    id: display.id,
    bounds: { ...display.bounds },
    workArea: { ...display.workArea },
    scaleFactor: display.scaleFactor || 1,
  };
}

// Use the existing observation only. Do not capture again or send its path
// or pixels to the overlay. Expired observations keep the default ink.
function readBackground(file: string, layout: ComputedOverlayLayout) {
  const records = process.env.COCO_RECORDS_DIR;
  if (
    !records ||
    path.dirname(file) !== path.resolve(records, 'screenshots') ||
    !/\.(jpg|png)$/i.test(file) ||
    !fs.lstatSync(file, { throwIfNoEntry: false })?.isFile()
  ) {
    return undefined;
  }
  const image = nativeImage.createFromPath(file);
  if (image.isEmpty()) return undefined;
  const pixels = image.resize({ ...GRID, quality: 'good' }).toBitmap();
  return makeBackgroundSampler(pixels, layout.windowBounds);
}

export default function createSuggestionOverlay(deps: SuggestionOverlayDeps) {
  let overlayWindow: BrowserWindow | null = null;
  let activePayload: SuggestionOverlayPayload | null = null;
  let activeLayout: ComputedOverlayLayout | null = null;
  let cardSize = {
    width: DEFAULT_OVERLAY_CARD_WIDTH,
    height: DEFAULT_OVERLAY_CARD_HEIGHT,
  };
  let isInteractive = false;
  let options: OverlayLayoutOptions = {};
  let sample: ReturnType<typeof readBackground>;
  const releaseBackground = () => {
    options = {};
    sample = undefined;
  };

  const readDisplays = () => {
    const primary = deps.getPrimaryDisplay
      ? deps.getPrimaryDisplay()
      : toDisplayInfo(screen.getPrimaryDisplay());
    const all = deps.getAllDisplays
      ? deps.getAllDisplays()
      : screen.getAllDisplays().map(toDisplayInfo);
    return { primary, all: all.length > 0 ? all : [primary] };
  };

  const setClickThrough = (win: BrowserWindow | null, interactive: boolean) => {
    if (!win || win.isDestroyed()) return;
    isInteractive = interactive;
    win.setIgnoreMouseEvents(!interactive, { forward: true });
  };

  const syncWindowBounds = (
    win: BrowserWindow,
    layout: ComputedOverlayLayout,
  ) => {
    const { x, y, width, height } = layout.windowBounds;
    win.setBounds({ x, y, width, height }, false);
  };

  const ensureOverlayWindow = (
    layout: ComputedOverlayLayout,
  ): BrowserWindow => {
    if (overlayWindow && !overlayWindow.isDestroyed()) {
      syncWindowBounds(overlayWindow, layout);
      return overlayWindow;
    }

    const { x, y, width, height } = layout.windowBounds;
    const win = new BrowserWindow({
      ...fullscreenCompanionOptions(),
      show: false,
      x,
      y,
      width,
      height,
      transparent: true,
      backgroundColor: '#00000000',
      frame: false,
      alwaysOnTop: true,
      hasShadow: false,
      resizable: false,
      movable: false,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      focusable: false,
      acceptFirstMouse: true,
      skipTaskbar: true,
      webPreferences: {
        preload: deps.preload(),
        backgroundThrottling: false,
      },
    });

    if (process.platform === 'darwin') {
      win.excludedFromShownWindowsMenu = true;
    }

    configureFullscreenCompanionWindow(win);
    attachSuggestionBackdrop(win);
    setClickThrough(win, false);

    const url = `${resolveHtmlPath('index.html')}?view=suggestion-overlay`;
    win.loadURL(url);

    win.webContents.on('did-finish-load', () => {
      if (
        win !== overlayWindow ||
        win.isDestroyed() ||
        !activePayload ||
        !activeLayout
      ) {
        return;
      }
      win.webContents.send('suggestion-overlay-show', {
        payload: activePayload,
        layout: activeLayout,
      });
    });

    win.on('ready-to-show', () => {
      if (win !== overlayWindow || win.isDestroyed() || !activePayload) return;
      win.showInactive();
    });

    win.on('closed', () => {
      if (win !== overlayWindow) return;
      overlayWindow = null;
      activePayload = null;
      activeLayout = null;
      releaseBackground();
      isInteractive = false;
    });

    overlayWindow = win;
    return win;
  };

  const showOverlay = (
    rawPayload: Omit<SuggestionOverlayPayload, 'id'> & { id?: string },
    observationImage?: string,
  ): ComputedOverlayLayout => {
    const payload: SuggestionOverlayPayload = {
      ...rawPayload,
      id: rawPayload.id || randomUUID(),
    };
    cardSize = {
      width: DEFAULT_OVERLAY_CARD_WIDTH,
      height: DEFAULT_OVERLAY_CARD_HEIGHT,
    };

    const { all, primary } = readDisplays();
    // Normalized coordinates are relative to the captured monitor. Sensing
    // embeds its CoreGraphics display ID in the screenshot filename.
    const displayId = observationImage?.match(
      /_monitor-display_id-(\d+)_/,
    )?.[1];
    const display = displayId && all.find((d) => String(d.id) === displayId);
    if (display && payload.target && !payload.target.display_bounds) {
      payload.target = { ...payload.target, display_bounds: display.bounds };
    }
    // Freeze the pointer at arrival so moving to read the hint won't chase it.
    releaseBackground();
    options = { cursor: screen.getCursorScreenPoint?.() };
    const place = () =>
      computeOverlayLayout(payload.target, all, primary, cardSize, options);
    let layout = place();
    if (
      observationImage &&
      (!displayId || displayId === String(layout.displayId))
    ) {
      const background = readBackground(observationImage, layout);
      if (background) {
        sample = background;
        options.backgroundCost = (card) => background(card).cost;
        layout = place();
        payload.lightBackground =
          background(layout.card).light ?? payload.lightBackground;
      }
    }

    const reusing = Boolean(overlayWindow && !overlayWindow.isDestroyed());
    activePayload = payload;
    activeLayout = layout;

    const win = ensureOverlayWindow(layout);
    setClickThrough(win, false);

    if (reusing) {
      win.webContents.send('suggestion-overlay-show', { payload, layout });
      win.showInactive();
    }

    log.info(
      `[SuggestionOverlay] show id=${payload.id} display=${layout.displayId} placement=${layout.placement} fallback=${layout.isFallback}`,
    );
    return layout;
  };

  const dismissOverlay = () => {
    const previous = activePayload;
    activePayload = null;
    activeLayout = null;
    releaseBackground();
    if (overlayWindow && !overlayWindow.isDestroyed()) {
      setClickThrough(overlayWindow, false);
      overlayWindow.hide();
      overlayWindow.destroy();
    }
    overlayWindow = null;
    isInteractive = false;
    if (previous) {
      deps.onDismissed?.(previous);
    }
  };

  deps.ipc.removeAllListeners('suggestion-overlay-pointer');
  deps.ipc.on(
    'suggestion-overlay-pointer',
    (event, { interactive }: { interactive?: boolean } = {}) => {
      if (!overlayWindow || overlayWindow.isDestroyed()) return;
      if (event?.sender && event.sender !== overlayWindow.webContents) return;
      setClickThrough(overlayWindow, interactive === true);
    },
  );

  deps.ipc.removeAllListeners('suggestion-overlay-resize');
  deps.ipc.on(
    'suggestion-overlay-resize',
    (event, size: { width?: unknown; height?: unknown } = {}) => {
      if (!overlayWindow || overlayWindow.isDestroyed() || !activePayload)
        return;
      if (event?.sender && event.sender !== overlayWindow.webContents) return;
      const width = Number(size.width);
      const height = Number(size.height);
      if (
        !(
          Number.isFinite(width) &&
          width > 0 &&
          Number.isFinite(height) &&
          height > 0
        )
      ) {
        return;
      }
      const nextWidth = Math.ceil(width);
      const nextHeight = Math.ceil(height);
      if (
        Math.abs(nextWidth - cardSize.width) < 2 &&
        Math.abs(nextHeight - cardSize.height) < 2
      ) {
        return;
      }
      cardSize = { width: nextWidth, height: nextHeight };
      const { all, primary } = readDisplays();
      const layout = computeOverlayLayout(
        activePayload.target,
        all,
        primary,
        cardSize,
        options,
      );
      activeLayout = layout;
      syncWindowBounds(overlayWindow, layout);
      const lightBackground = sample?.(layout.card).light;
      if (lightBackground !== undefined)
        activePayload.lightBackground = lightBackground;
      overlayWindow.webContents.send('suggestion-overlay-layout', {
        layout,
        lightBackground,
      });
    },
  );

  deps.ipc.removeAllListeners('suggestion-overlay-painted');
  deps.ipc.on('suggestion-overlay-painted', (event) => {
    if (!overlayWindow || overlayWindow.isDestroyed() || !activePayload) return;
    if (event?.sender && event.sender !== overlayWindow.webContents) return;
    overlayWindow.showInactive();
  });

  deps.ipc.removeAllListeners('suggestion-overlay-dismiss');
  deps.ipc.on(
    'suggestion-overlay-dismiss',
    (event, target?: { id?: string }) => {
      if (target?.id && target.id !== activePayload?.id) return;
      if (
        overlayWindow &&
        !overlayWindow.isDestroyed() &&
        event?.sender &&
        event.sender !== overlayWindow.webContents
      ) {
        return;
      }
      dismissOverlay();
    },
  );

  deps.ipc.removeHandler('suggestion-overlay-copy');
  deps.ipc.handle(
    'suggestion-overlay-copy',
    (_event, { text }: { text?: unknown } = {}) => {
      const copyText = typeof text === 'string' ? text : '';
      if (!copyText) return { ok: false };
      if (deps.writeClipboard) {
        deps.writeClipboard(copyText);
      } else {
        clipboard.writeText(copyText);
      }
      return { ok: true };
    },
  );

  return {
    showOverlay,
    dismissOverlay,
    dismissForObservation: (id: string) => {
      if (id && activePayload?.observationId === id) dismissOverlay();
    },
    isVisible: () =>
      Boolean(overlayWindow && !overlayWindow.isDestroyed() && activePayload),
    isInteractive: () => isInteractive,
    getActiveLayout: () => activeLayout,
  };
}
