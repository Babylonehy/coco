import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import '../App.css';
import './SuggestionOverlayView.css';
import RatingButtons, { type Rating } from './RatingButtons';
import {
  resolveOverlayCopyText,
  type ComputedOverlayLayout,
  type OverlayConnector,
  type SuggestionOverlayPayload,
  type SuggestionOverlayRenderState,
} from '../../shared/suggestion-overlay';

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

function connectorPath(connector: OverlayConnector): string {
  if (connector.elbow) {
    return `M ${connector.from.x} ${connector.from.y} L ${connector.elbow.x} ${connector.elbow.y} L ${connector.to.x} ${connector.to.y}`;
  }
  return `M ${connector.from.x} ${connector.from.y} L ${connector.to.x} ${connector.to.y}`;
}

export interface SuggestionOverlayCanvasProps {
  payload: SuggestionOverlayPayload;
  layout: ComputedOverlayLayout;
  rating: Rating | null;
  copied: boolean;
  feedbackNote?: string | null;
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
  rating,
  copied,
  onCopy,
  onRate,
  onDismiss,
  feedbackNote = null,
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
  const pathD = layout.connector ? connectorPath(layout.connector) : null;

  return (
    <div
      className="suggestion-overlay-root"
      data-testid="suggestion-overlay-root"
      data-placement={layout.placement}
      data-fallback={layout.isFallback ? 'true' : 'false'}
    >
      <svg
        className="suggestion-overlay-svg"
        data-testid="suggestion-overlay-svg"
        viewBox={`0 0 ${layout.windowBounds.width} ${layout.windowBounds.height}`}
        aria-hidden="true"
      >
        {layout.targetRect && (
          <g data-testid="overlay-target-highlight">
            <rect
              className="suggestion-overlay-target-halo"
              x={layout.targetRect.x - 2}
              y={layout.targetRect.y - 2}
              width={layout.targetRect.width + 4}
              height={layout.targetRect.height + 4}
              rx={10}
              ry={10}
            />
            <rect
              className="suggestion-overlay-target-box"
              x={layout.targetRect.x}
              y={layout.targetRect.y}
              width={layout.targetRect.width}
              height={layout.targetRect.height}
              rx={8}
              ry={8}
            />
          </g>
        )}

        {layout.anchor && !layout.targetRect && (
          <g data-testid="overlay-target-anchor">
            <circle
              className="suggestion-overlay-anchor-ring"
              cx={layout.anchor.x}
              cy={layout.anchor.y}
              r={12}
            />
            <circle
              className="suggestion-overlay-anchor-dot"
              cx={layout.anchor.x}
              cy={layout.anchor.y}
              r={4.5}
            />
          </g>
        )}

        {layout.connector && pathD && (
          <g data-testid="overlay-connector">
            <path className="suggestion-overlay-connector-shadow" d={pathD} />
            <path className="suggestion-overlay-connector" d={pathD} />
            <circle
              className="suggestion-overlay-connector-tip"
              cx={layout.connector.from.x}
              cy={layout.connector.from.y}
              r={3.5}
            />
          </g>
        )}
      </svg>

      <div
        ref={cardRef}
        className="suggestion-overlay-card"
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
        <div className="suggestion-overlay-header">
          <div className="suggestion-overlay-title-wrap">
            <span className="suggestion-overlay-brand-dot" aria-hidden="true" />
            <h2 className="suggestion-overlay-title">
              {payload.title || 'Coco suggestion'}
            </h2>
          </div>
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
          <Markdown remarkPlugins={[remarkGfm]} skipHtml>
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
            {feedbackNote && (
              <span
                className="suggestion-overlay-status-pill"
                role="status"
                aria-live="polite"
              >
                {feedbackNote}
              </span>
            )}
            <RatingButtons
              value={rating}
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
  feedbackNote: null,
  onChatAbout: undefined,
  onInteractiveChange: undefined,
  onCardResize: undefined,
};

export default function SuggestionOverlayView() {
  const [state, setState] = useState<SuggestionOverlayRenderState | null>(null);
  const [rating, setRating] = useState<Rating | null>(null);
  const [copied, setCopied] = useState(false);
  const [feedbackNote, setFeedbackNote] = useState<string | null>(null);
  const shownAtRef = useRef<number>(Date.now());
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const feedbackTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    const ipc = window.electron?.ipcRenderer;
    const removeShow = ipc?.on('suggestion-overlay-show', (raw: unknown) => {
      const next = raw as SuggestionOverlayRenderState | undefined;
      if (!next?.payload || !next?.layout) return;
      shownAtRef.current = Date.now();
      setState(next);
      setRating(null);
      setCopied(false);
      setFeedbackNote(null);
      ipc.sendMessage('suggestion-overlay-pointer', { interactive: false });
    });

    const removeLayout = ipc?.on(
      'suggestion-overlay-layout',
      (raw: unknown) => {
        const nextLayout = (
          raw as { layout?: ComputedOverlayLayout } | undefined
        )?.layout;
        if (!nextLayout) return;
        setState((prev) => (prev ? { ...prev, layout: nextLayout } : prev));
      },
    );

    return () => {
      if (typeof removeShow === 'function') removeShow();
      if (typeof removeLayout === 'function') removeLayout();
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
      if (feedbackTimerRef.current) clearTimeout(feedbackTimerRef.current);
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

  if (!state) return null;

  const { payload, layout } = state;
  const ipc = window.electron?.ipcRenderer;

  const handleInteractiveChange = (interactive: boolean) => {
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
    if (rating === nextRating) return;
    const previousRating = rating;
    setRating(nextRating);
    const ratedAt = Math.floor(Date.now() / 1000);
    const copyText = resolveOverlayCopyText(payload);

    if (payload.observationId) {
      ipc?.sendMessage('activity-support-rated', {
        observationId: payload.observationId,
        rating: nextRating,
        ratedAt,
      });
    }

    ipc?.sendMessage('training-feedback', {
      kind: nextRating === 'up' ? 'thumbs_up' : 'thumbs_down',
      previous_kind: previousRating ? `thumbs_${previousRating}` : null,
      surface: 'overlay',
      observation_id: payload.observationId ?? null,
      status: payload.status,
      latency_s: (Date.now() - shownAtRef.current) / 1000,
      text: copyText || null,
    });

    setFeedbackNote(previousRating ? 'Updated' : 'Thanks');
    if (feedbackTimerRef.current) clearTimeout(feedbackTimerRef.current);
    feedbackTimerRef.current = setTimeout(() => setFeedbackNote(null), 2200);
  };

  const handleDismiss = () => {
    ipc?.sendMessage('suggestion-overlay-pointer', { interactive: false });
    if (payload.observationId) {
      ipc?.sendMessage('training-feedback', {
        kind: 'dismiss',
        surface: 'overlay',
        observation_id: payload.observationId,
        status: payload.status,
        text: payload.rawObservation ?? null,
      });
    }
    ipc?.sendMessage('suggestion-overlay-dismiss');
    setState(null);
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
      rating={rating}
      copied={copied}
      feedbackNote={feedbackNote}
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
