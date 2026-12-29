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

export const DEFAULT_OVERLAY_CARD_WIDTH = 340;
export const DEFAULT_OVERLAY_CARD_HEIGHT = 188;
export const DEFAULT_OVERLAY_MARGIN = 16;
export const DEFAULT_OVERLAY_GAP = 28;

export interface OverlayLayoutOptions {
  margin?: number;
  gap?: number;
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
      rect.height > 0,
  );
}

function isValidAnchor(
  anchor: OverlayAnchor | null | undefined,
): anchor is OverlayAnchor {
  return Boolean(
    anchor && isFiniteNumber(anchor.x) && isFiniteNumber(anchor.y),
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

function buildConnector(
  side: Exclude<OverlayPlacementSide, 'fallback'>,
  focusBox: RectBox,
  anchorPoint: Point2D,
  card: RectBox,
): OverlayConnector {
  if (side === 'right') {
    const from: Point2D = {
      x: Math.round(focusBox.x + focusBox.width),
      y: Math.round(
        clamp(anchorPoint.y, focusBox.y, focusBox.y + focusBox.height),
      ),
    };
    const to: Point2D = {
      x: Math.round(card.x),
      y: Math.round(clamp(from.y, card.y + 18, card.y + card.height - 18)),
    };
    const midX = Math.round((from.x + to.x) / 2);
    return {
      from,
      elbow: from.y === to.y ? undefined : { x: midX, y: from.y },
      to,
    };
  }

  if (side === 'left') {
    const from: Point2D = {
      x: Math.round(focusBox.x),
      y: Math.round(
        clamp(anchorPoint.y, focusBox.y, focusBox.y + focusBox.height),
      ),
    };
    const to: Point2D = {
      x: Math.round(card.x + card.width),
      y: Math.round(clamp(from.y, card.y + 18, card.y + card.height - 18)),
    };
    const midX = Math.round((from.x + to.x) / 2);
    return {
      from,
      elbow: from.y === to.y ? undefined : { x: midX, y: from.y },
      to,
    };
  }

  if (side === 'bottom') {
    const from: Point2D = {
      x: Math.round(
        clamp(anchorPoint.x, focusBox.x, focusBox.x + focusBox.width),
      ),
      y: Math.round(focusBox.y + focusBox.height),
    };
    const to: Point2D = {
      x: Math.round(clamp(from.x, card.x + 24, card.x + card.width - 24)),
      y: Math.round(card.y),
    };
    const midY = Math.round((from.y + to.y) / 2);
    return {
      from,
      elbow: from.x === to.x ? undefined : { x: from.x, y: midY },
      to,
    };
  }

  // top
  const from: Point2D = {
    x: Math.round(
      clamp(anchorPoint.x, focusBox.x, focusBox.x + focusBox.width),
    ),
    y: Math.round(focusBox.y),
  };
  const to: Point2D = {
    x: Math.round(clamp(from.x, card.x + 24, card.x + card.width - 24)),
    y: Math.round(card.y + card.height),
  };
  const midY = Math.round((from.y + to.y) / 2);
  return {
    from,
    elbow: from.x === to.x ? undefined : { x: from.x, y: midY },
    to,
  };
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

  // Fallback when no spatial target coordinates are present: pin top-right of primary workArea.
  if (!validRect && !validAnchor) {
    const workLocal: RectBox = {
      x: primaryDisplay.workArea.x - primaryDisplay.bounds.x,
      y: primaryDisplay.workArea.y - primaryDisplay.bounds.y,
      width: primaryDisplay.workArea.width,
      height: primaryDisplay.workArea.height,
    };
    const width = Math.min(
      Math.round(cardSize.width),
      Math.max(200, workLocal.width - margin * 2),
    );
    const height = Math.min(
      Math.round(cardSize.height),
      Math.max(120, workLocal.height - margin * 2),
    );
    const x = Math.round(
      clamp(
        workLocal.x + workLocal.width - width - margin,
        workLocal.x + margin,
        workLocal.x + workLocal.width - width - margin,
      ),
    );
    const y = Math.round(workLocal.y + margin);

    return {
      displayId: primaryDisplay.id,
      windowBounds: { ...primaryDisplay.bounds },
      targetRect: null,
      anchor: null,
      card: { x, y, width, height },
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

  const workLocal: RectBox = {
    x: matchedDisplay.workArea.x - matchedDisplay.bounds.x,
    y: matchedDisplay.workArea.y - matchedDisplay.bounds.y,
    width: matchedDisplay.workArea.width,
    height: matchedDisplay.workArea.height,
  };

  const cardWidth = Math.min(
    Math.round(cardSize.width),
    Math.max(200, workLocal.width - margin * 2),
  );
  const cardHeight = Math.min(
    Math.round(cardSize.height),
    Math.max(120, workLocal.height - margin * 2),
  );

  const minX = workLocal.x + margin;
  const maxX = workLocal.x + workLocal.width - margin - cardWidth;
  const minY = workLocal.y + margin;
  const maxY = workLocal.y + workLocal.height - margin - cardHeight;

  const focusCenterX = focusBox.x + focusBox.width / 2;
  const focusCenterY = focusBox.y + focusBox.height / 2;

  const spaceRight =
    workLocal.x +
    workLocal.width -
    margin -
    (focusBox.x + focusBox.width + gap);
  const spaceLeft = focusBox.x - gap - (workLocal.x + margin);
  const spaceBottom =
    workLocal.y +
    workLocal.height -
    margin -
    (focusBox.y + focusBox.height + gap);
  const spaceTop = focusBox.y - gap - (workLocal.y + margin);

  const candidates: Array<{
    side: Exclude<OverlayPlacementSide, 'fallback'>;
    fits: boolean;
    available: number;
    rawX: number;
    rawY: number;
  }> = [
    {
      side: 'right',
      fits: spaceRight >= cardWidth,
      available: spaceRight,
      rawX: focusBox.x + focusBox.width + gap,
      rawY: focusCenterY - cardHeight / 2,
    },
    {
      side: 'left',
      fits: spaceLeft >= cardWidth,
      available: spaceLeft,
      rawX: focusBox.x - gap - cardWidth,
      rawY: focusCenterY - cardHeight / 2,
    },
    {
      side: 'bottom',
      fits: spaceBottom >= cardHeight,
      available: spaceBottom,
      rawX: focusCenterX - cardWidth / 2,
      rawY: focusBox.y + focusBox.height + gap,
    },
    {
      side: 'top',
      fits: spaceTop >= cardHeight,
      available: spaceTop,
      rawX: focusCenterX - cardWidth / 2,
      rawY: focusBox.y - gap - cardHeight,
    },
  ];

  const chosen =
    candidates.find((c) => c.fits) ??
    candidates.reduce((best, cur) =>
      cur.available > best.available ? cur : best,
    );

  const card: RectBox = {
    x: Math.round(clamp(chosen.rawX, minX, maxX)),
    y: Math.round(clamp(chosen.rawY, minY, maxY)),
    width: cardWidth,
    height: cardHeight,
  };

  const connector = buildConnector(
    chosen.side,
    focusBox,
    anchor ?? { x: focusCenterX, y: focusCenterY },
    card,
  );

  return {
    displayId: matchedDisplay.id,
    windowBounds: { ...matchedDisplay.bounds },
    targetRect,
    anchor,
    card,
    connector,
    placement: chosen.side,
    isFallback: false,
  };
}
