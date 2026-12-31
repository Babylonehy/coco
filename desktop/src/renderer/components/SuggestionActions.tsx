import { useEffect, useState } from 'react';

const icons = {
  copy: 'M9 9h10a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-8a2 2 0 0 1-2-2V9ZM15 6V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h1',
  copied: 'm4 12 5 5L20 6',
  close: 'M5.5 5.5 18.5 18.5M18.5 5.5 5.5 18.5',
  chat: 'M21 11.5a8.7 8.7 0 0 1-9 8.5 10 10 0 0 1-4-.88L3 21l1.42-4.8A8.1 8.1 0 0 1 3 11.5a9 8.5 0 0 1 18 0ZM8 10h8M8 14h5',
  run: 'M6 4.7a1 1 0 0 1 1.5-.86l12 7.3a1 1 0 0 1 0 1.72l-12 7.3a1 1 0 0 1-1.5-.86Z',
  next: 'M4 12h16m-7-7 7 7-7 7',
  back: 'M20 12H4m7-7-7 7 7 7',
  expand: 'M5 19 19 5M8 5h11v11',
  collapse: 'M19 5 5 19m11 0H5V8',
};

export function SuggestionAction({
  icon,
  label,
  onClick,
  disabled,
  className = '',
}: {
  icon: keyof typeof icons;
  label: string;
  onClick?: () => void;
  disabled?: boolean;
  className?: string;
}) {
  return (
    <button
      type="button"
      className={`suggestion-icon ${className}`}
      data-action={icon}
      title={label}
      aria-label={label}
      disabled={disabled}
      onClick={onClick}
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 24 24"
        width="17"
        height="17"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d={icons[icon]} />
      </svg>
    </button>
  );
}

export function SuggestionCopy({
  text,
  observationId,
  status,
}: {
  text?: string;
  observationId?: string;
  status?: string;
}) {
  const [copied, setCopied] = useState<string>();
  const done = Boolean(copied && text === copied);
  useEffect(() => {
    if (!done) return undefined;
    const timer = setTimeout(() => setCopied(undefined), 2000);
    return () => clearTimeout(timer);
  }, [done]);
  if (!text) return null;
  const copy = async () => {
    const result = (await window.electron?.ipcRenderer?.invoke?.(
      'suggestion-overlay-copy',
      { text, observationId, status },
    )) as { ok?: boolean } | undefined;
    if (!result?.ok) {
      if (!navigator.clipboard?.writeText) return;
      await navigator.clipboard.writeText(text);
    }
    setCopied(text);
  };
  return (
    <SuggestionAction
      icon={done ? 'copied' : 'copy'}
      label={done ? 'Copied to clipboard' : 'Copy suggestion'}
      onClick={copy}
    />
  );
}

export function SuggestionChat({
  run,
  onClick,
}: {
  run: boolean;
  onClick?: () => void;
}) {
  return (
    <SuggestionAction
      icon={run ? 'run' : 'chat'}
      label={run ? 'Run with Coco' : 'Chat with Coco'}
      onClick={onClick}
    />
  );
}
