import type { InstantSuggestion } from '../renderer/components/observation-types';

export type CoordinateSpace = 'logical' | 'physical' | 'normalized';

export interface OverlayRect {
  x: number;
  y: number;
  width: number;
  height: number;
  normalized?: boolean;
  coordinate_space?: CoordinateSpace;
}

export interface OverlayAnchor {
  x: number;
  y: number;
  normalized?: boolean;
  coordinate_space?: CoordinateSpace;
}

export interface OverlayDisplayBounds {
  x: number;
  y: number;
  width: number;
  height: number;
  scale_factor?: number;
}

export interface SpatialTarget {
  target_rect?: OverlayRect | null;
  anchor?: OverlayAnchor | null;
  display_bounds?: OverlayDisplayBounds | null;
}

export interface RectBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface Point2D {
  x: number;
  y: number;
}

export interface DisplayInfo {
  id: number;
  bounds: RectBox;
  workArea: RectBox;
  scaleFactor: number;
}

export type OverlayPlacementSide =
  | 'right'
  | 'left'
  | 'bottom'
  | 'top'
  | 'fallback';

export interface OverlayConnector {
  from: Point2D;
  elbow?: Point2D;
  to: Point2D;
}

export interface ComputedOverlayLayout {
  displayId: number;
  windowBounds: RectBox;
  /** Target highlight rectangle in overlay-window-local logical coordinates. */
  targetRect: RectBox | null;
  /** Target anchor point in overlay-window-local logical coordinates. */
  anchor: Point2D | null;
  /** Suggestion callout card box in overlay-window-local logical coordinates. */
  card: RectBox;
  /** Connector / leader line from target to card in overlay-window-local coordinates. */
  connector: OverlayConnector | null;
  placement: OverlayPlacementSide;
  isFallback: boolean;
}

export interface SuggestionOverlayPayload {
  id: string;
  keepOpen?: boolean;
  lightBackground?: boolean;
  title: string;
  message: string;
  copyText?: string;
  kind?: 'content' | 'delegate' | 'guidance';
  observationId?: string;
  status?: string;
  rawObservation?: string;
  suggestion?: InstantSuggestion;
  target?: SpatialTarget | null;
}

export interface SuggestionOverlayRenderState {
  payload: SuggestionOverlayPayload;
  layout: ComputedOverlayLayout;
}

const FENCED_CODE_RE = /```(?:[a-zA-Z0-9_+-]+)?\s*\n([\s\S]*?)\n```/;

/**
 * Extract the best copyable text for the overlay's one-click Copy button.
 * Prefers explicit `copyText`, then `suggestion.copyText`, then the first
 * fenced code snippet inside `message`, and finally the plain `message`.
 */
export function resolveOverlayCopyText(
  payload: Pick<
    SuggestionOverlayPayload,
    'copyText' | 'message' | 'suggestion'
  >,
): string {
  const explicit = payload.copyText?.trim();
  if (explicit) return explicit;
  const fromSuggestion = payload.suggestion?.copyText?.trim();
  if (fromSuggestion) return fromSuggestion;
  const rawMessage = payload.message ?? '';
  const codeMatch = rawMessage.match(FENCED_CODE_RE);
  if (codeMatch?.[1]?.trim()) {
    return codeMatch[1].trim();
  }
  return rawMessage.trim();
}

export function extractSpatialTarget(
  ...sources: Array<SpatialTarget | null | undefined>
): SpatialTarget | null {
  let targetRect: OverlayRect | null | undefined;
  let anchor: OverlayAnchor | null | undefined;
  let displayBounds: OverlayDisplayBounds | null | undefined;

  sources.forEach((src) => {
    if (!src) return;
    if (!targetRect && src.target_rect) targetRect = src.target_rect;
    if (!anchor && src.anchor) anchor = src.anchor;
    if (!displayBounds && src.display_bounds) {
      displayBounds = src.display_bounds;
    }
  });

  if (!targetRect && !anchor) return null;
  return {
    ...(targetRect ? { target_rect: targetRect } : {}),
    ...(anchor ? { anchor } : {}),
    ...(displayBounds ? { display_bounds: displayBounds } : {}),
  };
}
