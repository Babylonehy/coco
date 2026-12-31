import { useLayoutEffect, useRef } from 'react';

// Use the same box for the CSS fallback and the AppKit effect. Only geometry
// and the foreground palette cross IPC, never the underlying desktop pixels.
export default function SuggestionBackdrop({
  left,
  top,
  light,
}: {
  left?: number;
  top?: number;
  light?: boolean;
}) {
  const ref = useRef<HTMLSpanElement>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    const electron = window.electron;
    if (!el || electron?.platform !== 'darwin' ||
      typeof ResizeObserver === 'undefined' || !window.matchMedia) return undefined;
    const media = window.matchMedia('(prefers-color-scheme: light)');
    const report = () => {
      const { x, y, width, height } = el.getBoundingClientRect();
      if (width > 0 && height > 0)
        electron.ipcRenderer.sendMessage('suggestion-backdrop', {
          x,
          y,
          width,
          height,
          light: light ?? media.matches,
        });
    };
    const observer = new ResizeObserver(report);
    observer.observe(el);
    // Window resize also matters for a right-aligned toast of constant width.
    window.addEventListener('resize', report);
    media.addEventListener('change', report);
    report();
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', report);
      media.removeEventListener('change', report);
    };
  }, [left, top, light]);

  useLayoutEffect(
    () => () => {
      if (window.electron?.platform === 'darwin')
        window.electron.ipcRenderer.sendMessage('suggestion-backdrop', null);
    },
    [],
  );

  return <span ref={ref} className="suggestion-backdrop" aria-hidden="true" />;
}
