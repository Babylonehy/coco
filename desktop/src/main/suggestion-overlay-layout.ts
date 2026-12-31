import type {
  ComputedOverlayLayout,
  CoordinateSpace,
  DisplayInfo,
  OverlayAnchor,
  OverlayConnector,
  OverlayDisplayBounds,
  OverlayPlacementSide,
  OverlayRect,
  Point2D,
  RectBox,
  SpatialTarget,
} from '../shared/suggestion-overlay';

export const DEFAULT_OVERLAY_CARD_WIDTH = 400;
export const DEFAULT_OVERLAY_CARD_HEIGHT = 188;
export const DEFAULT_OVERLAY_MARGIN = 16;
// Leave room for adjacent lines that extend past the marked text.
export const DEFAULT_OVERLAY_GAP = 128;

export interface OverlayLayoutOptions {
  margin?: number;
  gap?: number;
  /** Pointer position in global logical screen coordinates. */
  cursor?: Point2D;
  /** Estimated text or visual clutter, from 0 to 1, in a display-local box. */
  backgroundCost?: (card: RectBox) => number;
}

type TargetSide = Exclude<OverlayPlacementSide, 'fallback'>;

interface PlacementCandidate {
  card: RectBox;
  side: OverlayPlacementSide;
  preference: number;
}

const CURSOR_CLEARANCE = 56;
const TARGET_CLEARANCE = 12;

function overlapArea(a: RectBox, b: RectBox): number {
  const width = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x);
  const height = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y);
  return Math.max(0, width) * Math.max(0, height);
}

function expandBox(box: RectBox, padding: number): RectBox {
  return {
    x: box.x - padding,
    y: box.y - padding,
    width: box.width + 2 * padding,
    height: box.height + 2 * padding,
  };
}

function choosePlacement(
  candidates: PlacementCandidate[],
  display: DisplayInfo,
  options: OverlayLayoutOptions,
  focus?: RectBox,
) {
  const { cursor, backgroundCost } = options;
  const work = display.workArea;
  const cursorBox =
    cursor &&
    cursor.x >= work.x &&
    cursor.x < work.x + work.width &&
    cursor.y >= work.y &&
    cursor.y < work.y + work.height
      ? expandBox(
          {
            x: cursor.x - display.bounds.x,
            y: cursor.y - display.bounds.y,
            width: 0,
            height: 0,
          },
          CURSOR_CLEARANCE,
        )
      : undefined;
  const safeFocus = focus && expandBox(focus, TARGET_CLEARANCE);
  // Score the actual clamped positions. The preferred gap is secondary to
  // keeping the target and the area around the pointer clear.
  const rated = candidates.map((candidate) => ({
    ...candidate,
    targetOverlap: focus ? overlapArea(candidate.card, focus) : 0,
    pointerOverlap: cursorBox ? overlapArea(candidate.card, cursorBox) : 0,
    paddingOverlap: safeFocus ? overlapArea(candidate.card, safeFocus) : 0,
  }));
  rated.sort(
    (a, b) =>
      a.targetOverlap - b.targetOverlap ||
      a.pointerOverlap - b.pointerOverlap ||
      a.paddingOverlap - b.paddingOverlap ||
      a.preference - b.preference,
  );
  const best = rated[0];

  if (!backgroundCost) return best;

  let chosen = best;
  let chosenCost = Infinity;
  const measured = new Map<string, number>();
  for (const candidate of rated) {
    if (
      candidate.targetOverlap !== best.targetOverlap ||
      candidate.pointerOverlap !== best.pointerOverlap ||
      candidate.paddingOverlap !== best.paddingOverlap
    )
      break;
    const { card } = candidate;
    const key = `${card.x},${card.y}`;
    let cost = measured.get(key);
    if (cost === undefined) {
      const estimate = backgroundCost(card);
      cost = Number.isFinite(estimate) ? clamp(estimate, 0, 1) : 0;
      measured.set(key, cost);
    }
    const score = cost + candidate.preference;
    if (score < chosenCost) {
      chosenCost = score;
      chosen = candidate;
    }
  }
  return chosen;
}

function workAreaLocally(display: DisplayInfo): RectBox {
  return {
    ...display.workArea,
    x: display.workArea.x - display.bounds.x,
    y: display.workArea.y - display.bounds.y,
  };
}

function cardPositions(
  work: RectBox,
  size: { width: number; height: number },
  margin: number,
) {
  const insetX = Math.min(margin, Math.max(0, (work.width - 1) / 2));
  const insetY = Math.min(margin, Math.max(0, (work.height - 1) / 2));
  const width = Math.max(
    1,
    Math.min(Math.round(size.width), work.width - 2 * insetX),
  );
  const height = Math.max(
    1,
    Math.min(Math.round(size.height), work.height - 2 * insetY),
  );
  const minX = work.x + insetX;
  const maxX = work.x + work.width - insetX - width;
  const minY = work.y + insetY;
  const maxY = work.y + work.height - insetY - height;
  const cardAt = (x: number, y: number): RectBox => ({
    x: Math.round(clamp(x, minX, maxX)),
    y: Math.round(clamp(y, minY, maxY)),
    width,
    height,
  });
  return { cardAt, width, height, minX, maxX, minY, maxY };
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function clamp(value: number, min: number, max: number): number {
  if (max < min) return min;
  return Math.max(min, Math.min(value, max));
}

function isValidRect(
  rect: OverlayRect | null | undefined,
): rect is OverlayRect {
  return Boolean(
    rect &&
      isFiniteNumber(rect.x) &&
      isFiniteNumber(rect.y) &&
      isFiniteNumber(rect.width) &&
      isFiniteNumber(rect.height) &&
      rect.width > 0 &&
      rect.height > 0 &&
      (inferRectSpace(rect) !== 'normalized' ||
        (rect.x >= 0 &&
          rect.y >= 0 &&
          rect.x + rect.width <= 1 &&
          rect.y + rect.height <= 1)),
  );
}

function isValidAnchor(
  anchor: OverlayAnchor | null | undefined,
): anchor is OverlayAnchor {
  return Boolean(
    anchor &&
      isFiniteNumber(anchor.x) &&
      isFiniteNumber(anchor.y) &&
      (inferAnchorSpace(anchor) !== 'normalized' ||
        (anchor.x >= 0 && anchor.x <= 1 && anchor.y >= 0 && anchor.y <= 1)),
  );
}

function isValidDisplayBounds(
  bounds: OverlayDisplayBounds | null | undefined,
): bounds is OverlayDisplayBounds {
  return Boolean(
    bounds &&
      isFiniteNumber(bounds.x) &&
      isFiniteNumber(bounds.y) &&
      isFiniteNumber(bounds.width) &&
      isFiniteNumber(bounds.height) &&
      bounds.width > 0 &&
      bounds.height > 0,
  );
}

function inferRectSpace(rect: OverlayRect): CoordinateSpace {
  if (rect.coordinate_space) return rect.coordinate_space;
  if (rect.normalized === true) return 'normalized';
  if (rect.normalized === false) return 'logical';
  if (
    rect.x >= 0 &&
    rect.y >= 0 &&
    rect.x <= 1 &&
    rect.y <= 1 &&
    rect.width <= 1 &&
    rect.height <= 1
  ) {
    return 'normalized';
  }
  return 'logical';
}

function inferAnchorSpace(anchor: OverlayAnchor): CoordinateSpace {
  if (anchor.coordinate_space) return anchor.coordinate_space;
  if (anchor.normalized === true) return 'normalized';
  if (anchor.normalized === false) return 'logical';
  if (anchor.x >= 0 && anchor.y >= 0 && anchor.x <= 1 && anchor.y <= 1) {
    return 'normalized';
  }
  return 'logical';
}

function containsPoint(box: RectBox, point: Point2D): boolean {
  return (
    point.x >= box.x &&
    point.x <= box.x + box.width &&
    point.y >= box.y &&
    point.y <= box.y + box.height
  );
}

function distanceToBox(box: RectBox, point: Point2D): number {
  const dx = Math.max(box.x - point.x, 0, point.x - (box.x + box.width));
  const dy = Math.max(box.y - point.y, 0, point.y - (box.y + box.height));
  return Math.hypot(dx, dy);
}

function physicalBoundsOf(display: DisplayInfo): RectBox {
  const scale = display.scaleFactor > 0 ? display.scaleFactor : 1;
  return {
    x: display.bounds.x * scale,
    y: display.bounds.y * scale,
    width: display.bounds.width * scale,
    height: display.bounds.height * scale,
  };
}

function matchDisplayByPoint(
  point: Point2D,
  space: CoordinateSpace,
  displays: DisplayInfo[],
  primaryDisplay: DisplayInfo,
): DisplayInfo {
  if (displays.length === 0) return primaryDisplay;
  if (space === 'normalized') return primaryDisplay;

  const boxOf = (d: DisplayInfo) =>
    space === 'physical' ? physicalBoundsOf(d) : d.bounds;

  const containing = displays.find((d) => containsPoint(boxOf(d), point));
  if (containing) return containing;

  let nearest = primaryDisplay;
  let bestDistance = Number.POSITIVE_INFINITY;
  displays.forEach((d) => {
    const dist = distanceToBox(boxOf(d), point);
    if (dist < bestDistance) {
      bestDistance = dist;
      nearest = d;
    }
  });
  return nearest;
}

function matchDisplayByBounds(
  displayBounds: OverlayDisplayBounds,
  displays: DisplayInfo[],
  primaryDisplay: DisplayInfo,
): DisplayInfo {
  const scale =
    isFiniteNumber(displayBounds.scale_factor) && displayBounds.scale_factor > 0
      ? displayBounds.scale_factor
      : 1;

  // 1. Direct logical match
  const exactLogical = displays.find(
    (d) =>
      Math.abs(d.bounds.x - displayBounds.x) <= 2 &&
      Math.abs(d.bounds.y - displayBounds.y) <= 2 &&
      Math.abs(d.bounds.width - displayBounds.width) <= 2 &&
      Math.abs(d.bounds.height - displayBounds.height) <= 2,
  );
  if (exactLogical) return exactLogical;

  // 2. Physical bounds match (e.g. screenshot capture reported physical pixels)
  const exactPhysical = displays.find((d) => {
    const s = d.scaleFactor > 0 ? d.scaleFactor : scale;
    return (
      Math.abs(d.bounds.width * s - displayBounds.width) <= 4 &&
      Math.abs(d.bounds.height * s - displayBounds.height) <= 4 &&
      (Math.abs(d.bounds.x * s - displayBounds.x) <= 4 ||
        Math.abs(d.bounds.x - displayBounds.x) <= 4) &&
      (Math.abs(d.bounds.y * s - displayBounds.y) <= 4 ||
        Math.abs(d.bounds.y - displayBounds.y) <= 4)
    );
  });
  if (exactPhysical) return exactPhysical;

  // 3. Nearest display to the center of displayBounds
  const center: Point2D = {
    x: displayBounds.x + displayBounds.width / 2,
    y: displayBounds.y + displayBounds.height / 2,
  };
  return matchDisplayByPoint(center, 'logical', displays, primaryDisplay);
}

function resolveScaleFactor(
  display: DisplayInfo,
  displayBounds?: OverlayDisplayBounds | null,
): number {
  if (displayBounds?.scale_factor && displayBounds.scale_factor > 0) {
    return displayBounds.scale_factor;
  }
  if (display.scaleFactor > 0) return display.scaleFactor;
  return 1;
}

function mapRectToLocal(
  rect: OverlayRect,
  display: DisplayInfo,
  displayBounds?: OverlayDisplayBounds | null,
): RectBox {
  const space = inferRectSpace(rect);
  let x: number;
  let y: number;
  let width: number;
  let height: number;

  if (space === 'normalized') {
    x = rect.x * display.bounds.width;
    y = rect.y * display.bounds.height;
    width = rect.width * display.bounds.width;
    height = rect.height * display.bounds.height;
  } else if (space === 'physical') {
    const scale = resolveScaleFactor(display, displayBounds);
    const originX = displayBounds ? displayBounds.x : display.bounds.x * scale;
    const originY = displayBounds ? displayBounds.y : display.bounds.y * scale;
    x = (rect.x - originX) / scale;
    y = (rect.y - originY) / scale;
    width = rect.width / scale;
    height = rect.height / scale;
  } else {
    x = rect.x - display.bounds.x;
    y = rect.y - display.bounds.y;
    width = rect.width;
    height = rect.height;
  }

  const clampedX = clamp(x, 0, Math.max(0, display.bounds.width - 1));
  const clampedY = clamp(y, 0, Math.max(0, display.bounds.height - 1));
  const clampedWidth = clamp(width, 1, display.bounds.width - clampedX);
  const clampedHeight = clamp(height, 1, display.bounds.height - clampedY);

  return {
    x: Math.round(clampedX),
    y: Math.round(clampedY),
    width: Math.round(clampedWidth),
    height: Math.round(clampedHeight),
  };
}

function mapAnchorToLocal(
  anchor: OverlayAnchor,
  display: DisplayInfo,
  displayBounds?: OverlayDisplayBounds | null,
): Point2D {
  const space = inferAnchorSpace(anchor);
  let x: number;
  let y: number;

  if (space === 'normalized') {
    x = anchor.x * display.bounds.width;
    y = anchor.y * display.bounds.height;
  } else if (space === 'physical') {
    const scale = resolveScaleFactor(display, displayBounds);
    const originX = displayBounds ? displayBounds.x : display.bounds.x * scale;
    const originY = displayBounds ? displayBounds.y : display.bounds.y * scale;
    x = (anchor.x - originX) / scale;
    y = (anchor.y - originY) / scale;
  } else {
    x = anchor.x - display.bounds.x;
    y = anchor.y - display.bounds.y;
  }

  return {
    x: Math.round(clamp(x, 0, display.bounds.width)),
    y: Math.round(clamp(y, 0, display.bounds.height)),
  };
}

// Adapted from MiG-NJU/MiniSkydive's SkydiveScreenLabelLayer.leader (Apache-2.0).
// Use the nearest target edge rather than drawing over the referenced control.
function buildConnector(
  side: TargetSide,
  focus: RectBox,
  anchor: Point2D,
  card: RectBox,
): OverlayConnector | null {
  const minShaft = 18;
  if (side === 'right' || side === 'left') {
    const sign = side === 'right' ? -1 : 1;
    const from = {
      x: side === 'right' ? focus.x + focus.width : focus.x,
      y: clamp(anchor.y, focus.y, focus.y + focus.height),
    };
    const to = {
      x: side === 'right' ? card.x - 6 : card.x + card.width + 6,
      y: card.y + card.height / 2,
    };
    const distance = (from.x - to.x) * sign;
    if (distance < minShaft) return null;
    const inset = Math.min(36, distance * 0.4);
    const elbow = { x: to.x + sign * inset, y: to.y };
    return { from, elbow, to };
  }

  const from = {
    x: clamp(anchor.x, focus.x, focus.x + focus.width),
    y: side === 'bottom' ? focus.y + focus.height : focus.y,
  };
  const corner = Math.min(card.height, card.width) / 2;
  const to = {
    x: clamp(from.x, card.x + corner, card.x + card.width - corner),
    y: side === 'bottom' ? card.y : card.y + card.height,
  };
  const distance = side === 'bottom' ? to.y - from.y : from.y - to.y;
  return distance >= minShaft ? { from, to } : null;
}

function measuredSide(
  preferred: OverlayPlacementSide,
  focus: RectBox,
  card: RectBox,
): OverlayPlacementSide {
  const fits: Record<TargetSide, boolean> = {
    right: card.x >= focus.x + focus.width,
    left: card.x + card.width <= focus.x,
    bottom: card.y >= focus.y + focus.height,
    top: card.y + card.height <= focus.y,
  };
  if (preferred !== 'fallback' && fits[preferred]) return preferred;
  const directions = Object.keys(fits) as TargetSide[];
  return directions.find((side) => fits[side]) ?? 'fallback';
}

/**
 * Compute overlay window bounds, local target highlight, clamped callout card
 * placement, and SVG connector geometry across multi-display and HiDPI setups.
 */
export function computeOverlayLayout(
  target: SpatialTarget | null | undefined,
  displays: DisplayInfo[],
  primaryDisplay: DisplayInfo,
  cardSize: { width: number; height: number } = {
    width: DEFAULT_OVERLAY_CARD_WIDTH,
    height: DEFAULT_OVERLAY_CARD_HEIGHT,
  },
  options: OverlayLayoutOptions = {},
): ComputedOverlayLayout {
  const margin = options.margin ?? DEFAULT_OVERLAY_MARGIN;
  const gap = options.gap ?? DEFAULT_OVERLAY_GAP;
  const allDisplays = displays.length > 0 ? displays : [primaryDisplay];

  const validRect = isValidRect(target?.target_rect)
    ? target!.target_rect
    : null;
  const validAnchor = isValidAnchor(target?.anchor) ? target!.anchor : null;
  const validDisplayBounds = isValidDisplayBounds(target?.display_bounds)
    ? target!.display_bounds
    : null;

  // Without a usable target, stay at a work-area corner away from the cursor.
  if (!validRect && !validAnchor) {
    const display = validDisplayBounds
      ? matchDisplayByBounds(validDisplayBounds, allDisplays, primaryDisplay)
      : primaryDisplay;
    const { cardAt, minX, maxX, minY, maxY } = cardPositions(
      workAreaLocally(display),
      cardSize,
      margin,
    );
    const corners = [
      [maxX, minY],
      [minX, minY],
      [maxX, maxY],
      [minX, maxY],
    ];
    const { card } = choosePlacement(
      corners.map(([x, y], i) => ({
        card: cardAt(x, y),
        side: 'fallback',
        preference: i * 0.015,
      })),
      display,
      options,
    );

    return {
      displayId: display.id,
      windowBounds: { ...display.bounds },
      targetRect: null,
      anchor: null,
      card,
      connector: null,
      placement: 'fallback',
      isFallback: true,
    };
  }

  // Match the target display.
  let matchedDisplay = primaryDisplay;
  if (validDisplayBounds) {
    matchedDisplay = matchDisplayByBounds(
      validDisplayBounds,
      allDisplays,
      primaryDisplay,
    );
  } else if (validRect) {
    const space = inferRectSpace(validRect);
    const center: Point2D = {
      x: validRect.x + validRect.width / 2,
      y: validRect.y + validRect.height / 2,
    };
    matchedDisplay = matchDisplayByPoint(
      center,
      space,
      allDisplays,
      primaryDisplay,
    );
  } else if (validAnchor) {
    const space = inferAnchorSpace(validAnchor);
    matchedDisplay = matchDisplayByPoint(
      { x: validAnchor.x, y: validAnchor.y },
      space,
      allDisplays,
      primaryDisplay,
    );
  }

  const targetRect = validRect
    ? mapRectToLocal(validRect, matchedDisplay, validDisplayBounds)
    : null;
  let anchor: Point2D | null = null;
  if (validAnchor) {
    anchor = mapAnchorToLocal(validAnchor, matchedDisplay, validDisplayBounds);
  } else if (targetRect) {
    anchor = {
      x: Math.round(targetRect.x + targetRect.width / 2),
      y: Math.round(targetRect.y + targetRect.height / 2),
    };
  }

  const focusBox: RectBox = targetRect ?? {
    x: Math.max(0, (anchor?.x ?? 0) - 8),
    y: Math.max(0, (anchor?.y ?? 0) - 8),
    width: 16,
    height: 16,
  };

  const { cardAt, width, height, minX, maxX, minY, maxY } = cardPositions(
    workAreaLocally(matchedDisplay),
    cardSize,
    margin,
  );

  const focusCenterX = focusBox.x + focusBox.width / 2;
  const focusCenterY = focusBox.y + focusBox.height / 2;
  // Move sideways along each edge if the centered slot covers the pointer
  // or busy content. Try the tight slot too when the preferred gap won't fit.
  const vertical = [focusCenterY - height / 2, minY, maxY];
  const horizontal = [focusCenterX - width / 2, maxX, minX];
  const offsets = [...new Set([gap, Math.min(gap, TARGET_CLEARANCE), 0])];
  const candidates: PlacementCandidate[] = offsets.flatMap(
    (offset, gapIndex) => {
      const right = focusBox.x + focusBox.width + offset;
      const left = focusBox.x - width - offset;
      const bottom = focusBox.y + focusBox.height + offset;
      const top = focusBox.y - height - offset;
      const preference = gapIndex * 0.09;
      const placements: ReadonlyArray<readonly [TargetSide, RectBox[]]> = [
        ['right', vertical.map((y) => cardAt(right, y))],
        ['left', vertical.map((y) => cardAt(left, y))],
        ['bottom', horizontal.map((x) => cardAt(x, bottom))],
        ['top', horizontal.map((x) => cardAt(x, top))],
      ];
      return placements.flatMap(([side, cards], sideIndex) =>
        cards.map((card, alignment) => ({
          card,
          side,
          preference:
            preference + sideIndex * 0.02 + Number(alignment > 0) * 0.08,
        })),
      );
    },
  );
  const {
    card,
    side: preferred,
    targetOverlap,
  } = choosePlacement(candidates, matchedDisplay, options, focusBox);
  const side = measuredSide(preferred, focusBox, card);
  const point = anchor ?? { x: focusCenterX, y: focusCenterY };
  const connectorTarget = targetRect ?? {
    ...point,
    width: 0,
    height: 0,
  };
  const connector =
    targetOverlap === 0 && side !== 'fallback'
      ? buildConnector(side, connectorTarget, point, card)
      : null;

  return {
    displayId: matchedDisplay.id,
    windowBounds: { ...matchedDisplay.bounds },
    targetRect,
    anchor,
    card,
    connector,
    placement: side,
    isFallback: false,
  };
}
