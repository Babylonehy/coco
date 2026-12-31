import { useCallback, useEffect, useRef, useState } from 'react';
import { AVATAR_SIZE, avatarSize } from '../../shared/avatar-size';

export default function useAvatarSize() {
  const [size, showSize] = useState<number>(AVATAR_SIZE.default);
  const revision = useRef(0);

  useEffect(() => {
    const ipc = window.electron?.ipcRenderer;
    if (!ipc) return undefined;
    const initial = revision.current;
    const remove = ipc.on('avatar-size-changed', (value) => {
      revision.current += 1;
      showSize(avatarSize(value));
    });
    void ipc.invoke('get-avatar-size')?.then((value) => {
      if (revision.current === initial && typeof value === 'number')
        showSize(avatarSize(value));
    });
    return () => {
      revision.current += 1;
      remove?.();
    };
  }, []);

  const setSize = useCallback((value: number) => {
    revision.current += 1;
    const next = avatarSize(value);
    showSize(next);
    window.electron?.ipcRenderer.sendMessage('set-avatar-size', next);
  }, []);

  return { size, setSize };
}
