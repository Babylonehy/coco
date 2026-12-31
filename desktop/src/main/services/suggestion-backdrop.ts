import { app, type BrowserWindow } from 'electron';
import { createRequire } from 'module';
import path from 'path';

interface BackdropModule {
  update: (
    handle: Buffer,
    x: number,
    y: number,
    width: number,
    height: number,
    light: boolean,
  ) => boolean;
}

export interface BackdropRect {
  x: number;
  y: number;
  width: number;
  height: number;
  light: boolean;
}

// Only the three suggestion windows install this listener. The renderer can
// describe a local box, but never provides a native handle or a module path.
export default function attachSuggestionBackdrop(win: BrowserWindow) {
  if (process.platform !== 'darwin' || !app?.isPackaged) return;
  const addonPath = path.join(
    process.resourcesPath,
    'suggestion-backdrop.node',
  );
  const addon: BackdropModule = createRequire(addonPath)(addonPath);
  const contents = win.webContents;
  contents.ipc.on('suggestion-backdrop', (event, rect: BackdropRect | null) => {
    if (win.isDestroyed() || event.senderFrame !== contents.mainFrame) return;
    if (!rect) {
      addon.update(win.getNativeWindowHandle(), 0, 0, 0, 0, false);
      return;
    }
    const { x, y, width, height, light } = rect;
    if (![x, y, width, height].every(Number.isFinite)) return;
    const zoom = contents.getZoomFactor();
    const bounds = win.getContentBounds();
    if (
      width <= 0 ||
      height <= 0 ||
      width * zoom > Math.min(bounds.width + 1, 960) ||
      height * zoom > Math.min(bounds.height + 1, 1200) ||
      x * zoom >= bounds.width ||
      y * zoom >= bounds.height ||
      x + width <= 0 ||
      y + height <= 0
    )
      return;
    addon.update(
      win.getNativeWindowHandle(),
      x * zoom,
      y * zoom,
      width * zoom,
      height * zoom,
      light === true,
    );
  });
}
