import { useCallback, useLayoutEffect, useRef } from 'react';

const SUGGESTION_DISPLAY_MS = 20_000;
const READ_AFTER_INTERACTION_MS = 5_000;

// The key identifies the displayed suggestion, even while its layout changes.
export default function useSuggestionExpiry(
  key: object | string | null,
  contentSelector: string,
  onExpire: () => void,
) {
  const expireRef = useRef(onExpire);
  const hoverRef = useRef<((hovered: boolean) => void) | null>(null);

  useLayoutEffect(() => {
    expireRef.current = onExpire;
  }, [onExpire]);

  useLayoutEffect(() => {
    if (!key) return undefined;

    let remainingMs = SUGGESTION_DISPLAY_MS;
    let deadline = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let hovered = false;
    let expired = false;

    const update = () => {
      if (expired) return;
      const selection = document.getSelection();
      const selected = Boolean(
        selection &&
          !selection.isCollapsed &&
          selection.anchorNode &&
          document
            .querySelector(contentSelector)
            ?.contains(selection.anchorNode),
      );
      if (hovered || selected) {
        if (timer !== undefined) {
          clearTimeout(timer);
          timer = undefined;
          remainingMs = Math.max(
            deadline - performance.now(),
            READ_AFTER_INTERACTION_MS,
          );
        }
      } else if (timer === undefined) {
        deadline = performance.now() + remainingMs;
        timer = setTimeout(() => {
          expired = true;
          expireRef.current();
        }, remainingMs);
      }
    };

    hoverRef.current = (nextHovered) => {
      hovered = nextHovered;
      update();
    };
    document.addEventListener('selectionchange', update);
    update();

    return () => {
      clearTimeout(timer);
      hoverRef.current = null;
      document.removeEventListener('selectionchange', update);
    };
  }, [key, contentSelector]);

  return useCallback((hovered: boolean) => hoverRef.current?.(hovered), []);
}
