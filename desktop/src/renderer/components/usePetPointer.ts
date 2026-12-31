import { useEffect, useRef } from 'react';
import { draggedAvatarSize } from '../../shared/avatar-size';
import { hitsPet, imageMask } from './pet-hit-test';

export default function usePetPointer(
  size: number,
  setSize: (next: number) => void,
) {
  const currentSize = useRef(size);
  currentSize.current = size;
  useEffect(() => {
    const ipc = window.electron?.ipcRenderer;
    let captured: {
      element: HTMLElement;
      pointerId: number;
      resize: { x: number; y: number; size: number } | null;
    } | null = null;
    let lastInside: boolean | undefined;
    const avatarHit = (x: number, y: number) => {
      const img = document.querySelector<HTMLImageElement>('#pet-image');
      if (!img) return false;
      const mask = imageMask(img);
      return Boolean(mask && hitsPet(mask, img.getBoundingClientRect(), x, y));
    };
    const update = (x: number, y: number) => {
      const control = document
        .elementFromPoint(x, y)
        ?.closest('.pet-actions-trigger, .pet-resize-grip');
      const inside = Boolean(captured || control || avatarHit(x, y));
      if (inside !== lastInside) {
        ipc?.sendMessage('avatar-pointer', { inside });
        lastInside = inside;
      }
    };
    // Main polls the screen cursor so stationary pointers, image changes and
    // movement over other applications all get re-evaluated.
    const unsubscribe = ipc?.on('avatar-pointer-position', (value: unknown) => {
      const point = value as { x: number; y: number };
      update(point.x, point.y);
    });
    const down = (event: PointerEvent) => {
      if (
        event.button !== 0 ||
        !(event.target instanceof HTMLElement) ||
        event.target.closest('button') ||
        captured
      )
        return;
      const resize = event.target.matches('.pet-resize-grip')
        ? { x: event.clientX, y: event.clientY, size: currentSize.current }
        : null;
      if (!resize && !avatarHit(event.clientX, event.clientY)) return;
      captured = { element: event.target, pointerId: event.pointerId, resize };
      event.target.setPointerCapture(event.pointerId);
      if (!resize) ipc?.sendMessage('avatar-pointer-drag', { phase: 'start' });
      event.preventDefault();
    };
    const move = (event: PointerEvent) => {
      if (captured && event.pointerId === captured.pointerId) {
        const { resize } = captured;
        if (resize) {
          const next = draggedAvatarSize(
            resize.size,
            event.clientX - resize.x,
            event.clientY - resize.y,
          );
          if (next !== currentSize.current) setSize(next);
        } else {
          ipc?.sendMessage('avatar-pointer-drag', { phase: 'move' });
        }
      }
      update(event.clientX, event.clientY);
    };
    const end = () => {
      if (!captured) return;
      const { element, pointerId, resize } = captured;
      captured = null;
      if (element.hasPointerCapture(pointerId))
        element.releasePointerCapture(pointerId);
      if (!resize) ipc?.sendMessage('avatar-pointer-drag', { phase: 'end' });
      lastInside = undefined;
    };
    window.addEventListener('pointerdown', down);
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', end);
    window.addEventListener('pointercancel', end);
    window.addEventListener('lostpointercapture', end);
    window.addEventListener('blur', end);
    return () => {
      end();
      unsubscribe?.();
      ipc?.sendMessage('avatar-pointer', { inside: false });
      window.removeEventListener('pointerdown', down);
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', end);
      window.removeEventListener('pointercancel', end);
      window.removeEventListener('lostpointercapture', end);
      window.removeEventListener('blur', end);
    };
  }, [setSize]);
}
