import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import '../App.css';
import './SuggestionOverlayView.css';
import RatingButtons, { type Rating } from './RatingButtons';
import SuggestionBackdrop from './SuggestionBackdrop';
import useSuggestionExpiry from './useSuggestionExpiry';
import {
  resolveOverlayCopyText,
  type ComputedOverlayLayout,
  type OverlayConnector,
  type SuggestionOverlayPayload,
  type SuggestionOverlayRenderState,
} from '../../shared/suggestion-overlay';

function TargetArrow({ connector }: { connector: OverlayConnector }) {
  // The connector stores the target first. Draw towards it so the tip points there.
  const { from: tip, elbow, to: start } = connector;
  const points = elbow ? [start, elbow, tip] : [start, tip];
  const x = Math.min(start.x, tip.x) - 12;
  const y = Math.min(start.y, tip.y) - 12;
  const width = Math.abs(start.x - tip.x) + 24;
  const height = Math.abs(start.y - tip.y) + 24;
  return (
    <svg
      className="suggestion-overlay-arrow"
      data-testid="overlay-connector"
      aria-hidden="true"
      style={{ left: x, top: y }}
      width={width}
      height={height}
      viewBox={`${x} ${y} ${width} ${height}`}
      fill="none"
      stroke="currentColor"
      strokeWidth="2.25"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <defs>
        <marker
          id="suggestion-arrow-tip"
          refX="12"
          refY="8"
          markerWidth="16"
          markerHeight="16"
          markerUnits="userSpaceOnUse"
          orient="auto"
        >
          <path d="M 2 2 L 12 8 L 2 14" />
        </marker>
      </defs>
      <polyline
        points={points.map((p) => `${p.x},${p.y}`).join(' ')}
        markerEnd="url(#suggestion-arrow-tip)"
      />
    </svg>
  );
}

function CopyIcon({ copied }: { copied: boolean }) {
  if (copied) {
    return (
      <svg
        viewBox="0 0 16 16"
        width="13"
        height="13"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d="M3 8.5 6.4 12 13 4.5" />
      </svg>
    );
  }
  return (
    <svg
      viewBox="0 0 16 16"
      width="13"
      height="13"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <rect x="5.5" y="5.5" width="8" height="8" rx="1.5" />
      <path d="M3.5 10.5h-.8A1.2 1.2 0 0 1 1.5 9.3V2.7A1.2 1.2 0 0 1 2.7 1.5h6.6a1.2 1.2 0 0 1 1.2 1.2v.8" />
    </svg>
  );
}

export interface SuggestionOverlayCanvasProps {
  payload: SuggestionOverlayPayload;
  layout: ComputedOverlayLayout;
  copied: boolean;
  onCopy: () => void;
  onRate: (rating: Rating) => void;
  onDismiss: () => void;
  onChatAbout?: () => void;
  onInteractiveChange?: (interactive: boolean) => void;
  onCardResize?: (size: { width: number; height: number }) => void;
}

export function SuggestionOverlayCanvas({
  payload,
  layout,
  copied,
  onCopy,
  onRate,
  onDismiss,
  onChatAbout = undefined,
  onInteractiveChange = undefined,
  onCardResize = undefined,
}: SuggestionOverlayCanvasProps) {
  const cardRef = useRef<HTMLDivElement | null>(null);

  useLayoutEffect(() => {
    const el = cardRef.current;
    if (!el || !onCardResize) return undefined;
    const report = () => {
      if (el.offsetWidth > 0 && el.offsetHeight > 0) {
        onCardResize({ width: el.offsetWidth, height: el.offsetHeight });
      }
    };
    report();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(report);
    observer.observe(el);
    return () => observer.disconnect();
  }, [onCardResize, payload.id, payload.message]);

  const copyText = resolveOverlayCopyText(payload);
  // macOS can constrain the panel below the menu bar. Align the drawing to
  // display-local coordinates even when the panel origin has moved.
  const dx = layout.windowBounds.x - window.screenX;
  const dy = layout.windowBounds.y - window.screenY;

  return (
    <div
      className="suggestion-overlay-root"
      data-testid="suggestion-overlay-root"
      data-placement={layout.placement}
      data-fallback={layout.isFallback ? 'true' : 'false'}
      data-light-background={payload.lightBackground ? 'true' : 'false'}
      style={{ transform: `translate(${dx}px, ${dy}px)` }}
    >
      {!layout.isFallback && layout.connector && (
        <TargetArrow connector={layout.connector} />
      )}
      <div
        ref={cardRef}
        className="suggestion-overlay-card floating-suggestion"
        data-testid="suggestion-overlay-card"
        role="dialog"
        aria-label={payload.title || 'Coco suggestion'}
        style={{
          left: `${layout.card.x}px`,
          top: `${layout.card.y}px`,
          width: `${layout.card.width}px`,
        }}
        onMouseEnter={() => onInteractiveChange?.(true)}
        onMouseLeave={() => onInteractiveChange?.(false)}
      >
        <SuggestionBackdrop
          left={layout.card.x + dx}
          top={layout.card.y + dy}
          light={payload.lightBackground === true}
        />
        <div className="suggestion-overlay-header">
          <h2 className="suggestion-overlay-title">
            {payload.title || 'Coco suggestion'}
          </h2>
          <button
            type="button"
            className="suggestion-overlay-dismiss"
            aria-label="Dismiss suggestion"
            title="Dismiss"
            onClick={onDismiss}
          >
            ×
          </button>
        </div>

        <div className="suggestion-overlay-body">
          <Markdown
            remarkPlugins={[remarkGfm]}
            skipHtml
            disallowedElements={['hr', 'input', 'img']}
          >
            {payload.message}
          </Markdown>
        </div>

        <div className="suggestion-overlay-footer">
          <div className="suggestion-overlay-actions">
            {copyText && (
              <button
                type="button"
                className={`suggestion-overlay-copy-btn${copied ? ' is-copied' : ''}`}
                onClick={onCopy}
                aria-label={copied ? 'Copied to clipboard' : 'Copy suggestion'}
                title={copied ? 'Copied' : 'Copy'}
              >
                <CopyIcon copied={copied} />
                <span>{copied ? 'Copied' : 'Copy'}</span>
              </button>
            )}
            {onChatAbout && payload.suggestion && (
              <button
                type="button"
                className="suggestion-overlay-chat-btn"
                onClick={onChatAbout}
              >
                {payload.suggestion.kind === 'delegate'
                  ? 'Run with Coco'
                  : 'Chat with Coco'}
              </button>
            )}
          </div>

          <div className="suggestion-overlay-feedback-wrap">
            <RatingButtons
              value={null}
              onRate={onRate}
              labels={{ up: 'Good suggestion', down: 'Not helpful' }}
              className="coco-rating--compact"
            />
          </div>
        </div>
      </div>
    </div>
  );
}

SuggestionOverlayCanvas.defaultProps = {
  onChatAbout: undefined,
  onInteractiveChange: undefined,
  onCardResize: undefined,
};

export default function SuggestionOverlayView() {
  const [state, setState] = useState<SuggestionOverlayRenderState | null>(null);
  const [copied, setCopied] = useState(false);
  const shownAtRef = useRef<number>(Date.now());
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    const ipc = window.electron?.ipcRenderer;
    const removeShow = ipc?.on('suggestion-overlay-show', (raw: unknown) => {
      const next = raw as SuggestionOverlayRenderState | undefined;
      if (!next?.payload || !next?.layout) return;
      shownAtRef.current = Date.now();
      setState(next);
      setCopied(false);
      ipc.sendMessage('suggestion-overlay-pointer', { interactive: false });
    });

    const removeLayout = ipc?.on(
      'suggestion-overlay-layout',
      (raw: unknown) => {
        const next = raw as {
          layout: ComputedOverlayLayout;
          lightBackground?: boolean;
        };
        if (!next?.layout) return;
        setState((prev) =>
          prev
            ? {
                layout: next.layout,
                payload: {
                  ...prev.payload,
                  lightBackground:
                    next.lightBackground ?? prev.payload.lightBackground,
                },
              }
            : prev,
        );
      },
    );

    return () => {
      if (typeof removeShow === 'function') removeShow();
      if (typeof removeLayout === 'function') removeLayout();
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
    };
  }, []);

  const activeId = state?.payload.id ?? null;
  useEffect(() => {
    if (!activeId) return undefined;
    let second = 0;
    const first = requestAnimationFrame(() => {
      second = requestAnimationFrame(() => {
        window.electron?.ipcRenderer.sendMessage('suggestion-overlay-painted');
      });
    });
    return () => {
      cancelAnimationFrame(first);
      cancelAnimationFrame(second);
    };
  }, [activeId]);

  const dismissOverlay = (id: string) => {
    const ipc = window.electron?.ipcRenderer;
    ipc?.sendMessage('suggestion-overlay-pointer', { interactive: false });
    ipc?.sendMessage('suggestion-overlay-dismiss', { id });
    setState((current) => (current?.payload.id === id ? null : current));
  };
  const hoverExpiry = useSuggestionExpiry(
    state && !state.payload.keepOpen ? state.payload.id : null,
    '.suggestion-overlay-card',
    () => {
      if (activeId !== null) dismissOverlay(activeId);
    },
  );

  if (!state) return null;

  const { payload, layout } = state;
  const ipc = window.electron?.ipcRenderer;

  const handleInteractiveChange = (interactive: boolean) => {
    hoverExpiry(interactive);
    ipc?.sendMessage('suggestion-overlay-pointer', { interactive });
  };

  const handleCardResize = (size: { width: number; height: number }) => {
    ipc?.sendMessage('suggestion-overlay-resize', size);
  };

  const handleCopy = async () => {
    const text = resolveOverlayCopyText(payload);
    if (!text) return;
    let ok = false;
    try {
      if (ipc?.invoke) {
        const res = (await ipc.invoke('suggestion-overlay-copy', {
          text,
          observationId: payload.observationId,
          status: payload.status,
        })) as { ok?: boolean } | undefined;
        ok = res?.ok === true;
      }
      if (!ok && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
        ok = true;
      }
    } catch {
      ok = false;
    }

    if (ok) {
      setCopied(true);
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
      copyTimerRef.current = setTimeout(() => setCopied(false), 2000);
    }
  };

  const handleRate = (nextRating: Rating) => {
    ipc?.sendMessage('training-feedback', {
      kind: nextRating === 'up' ? 'thumbs_up' : 'thumbs_down',
      previous_kind: null,
      surface: 'overlay',
      observation_id: payload.observationId ?? null,
      status: payload.status,
      latency_s: (Date.now() - shownAtRef.current) / 1000,
      text: resolveOverlayCopyText(payload) || null,
    });
    if (payload.observationId) {
      ipc?.sendMessage('activity-support-rated', {
        observationId: payload.observationId,
        rating: nextRating,
        ratedAt: Math.floor(Date.now() / 1000),
        surface: 'overlay',
      });
    }
    dismissOverlay(payload.id);
  };

  const handleDismiss = () => {
    if (payload.observationId) {
      ipc?.sendMessage('training-feedback', {
        kind: 'dismiss',
        surface: 'overlay',
        observation_id: payload.observationId,
        status: payload.status,
        text: payload.rawObservation ?? null,
      });
    }
    dismissOverlay(payload.id);
  };

  const handleChatAbout = payload.suggestion
    ? () => {
        ipc?.sendMessage('chat-about-suggestion', {
          observationId: payload.observationId,
          status: payload.status,
          rawObservation: payload.rawObservation,
          suggestion: payload.suggestion,
          surface: 'overlay',
          execute: payload.suggestion?.kind === 'delegate',
        });
      }
    : undefined;

  return (
    <SuggestionOverlayCanvas
      payload={payload}
      layout={layout}
      copied={copied}
      onCopy={() => {
        handleCopy().catch(() => {});
      }}
      onRate={handleRate}
      onDismiss={handleDismiss}
      onChatAbout={handleChatAbout}
      onInteractiveChange={handleInteractiveChange}
      onCardResize={handleCardResize}
    />
  );
}
