import { act, render } from '@testing-library/react';
import SuggestionBackdrop from '../renderer/components/SuggestionBackdrop';

it('reports only local geometry, follows layout changes and clears on unmount', () => {
  const sendMessage = jest.fn();
  const detach = jest.fn();
  const disconnect = jest.fn();
  const priorMedia = window.matchMedia;
  const priorObserver = window.ResizeObserver;
  const priorElectron = window.electron;
  let changed = () => {};
  (window as any).electron = {
    platform: 'darwin',
    ipcRenderer: { sendMessage },
  };
  window.matchMedia = jest.fn().mockReturnValue({
    matches: true,
    addEventListener: jest.fn(),
    removeEventListener: detach,
  });
  window.ResizeObserver = jest.fn().mockImplementation((fn) => {
    changed = fn;
    return { observe: jest.fn(), disconnect };
  });
  const rect = jest.spyOn(HTMLSpanElement.prototype, 'getBoundingClientRect');
  rect.mockReturnValue({ x: 90, y: 82, width: 400, height: 140 } as DOMRect);
  const { rerender, unmount } = render(<SuggestionBackdrop light={false} />);
  expect(sendMessage).toHaveBeenLastCalledWith('suggestion-backdrop', {
    x: 90,
    y: 82,
    width: 400,
    height: 140,
    light: false,
  });
  rect.mockReturnValue({ x: 90, y: 82, width: 400, height: 220 } as DOMRect);
  act(() => changed());
  expect(sendMessage).toHaveBeenLastCalledWith(
    'suggestion-backdrop',
    expect.objectContaining({ height: 220 }),
  );
  rect.mockReturnValue({ x: 234, y: 85, width: 400, height: 220 } as DOMRect);
  rerender(<SuggestionBackdrop left={234} top={85} />);
  expect(sendMessage).toHaveBeenLastCalledWith('suggestion-backdrop', {
    x: 234,
    y: 85,
    width: 400,
    height: 220,
    light: true,
  });
  unmount();
  expect(sendMessage).toHaveBeenLastCalledWith('suggestion-backdrop', null);
  expect(disconnect).toHaveBeenCalledTimes(2);
  expect(detach).toHaveBeenCalledTimes(2);
  rect.mockRestore();
  window.matchMedia = priorMedia;
  window.ResizeObserver = priorObserver;
  (window as any).electron = priorElectron;
});
