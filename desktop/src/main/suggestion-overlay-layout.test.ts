/** @jest-environment node */
import {
  computeOverlayLayout,
  DEFAULT_OVERLAY_GAP,
  DEFAULT_OVERLAY_MARGIN,
} from './suggestion-overlay-layout';
import {
  extractSpatialTarget,
  resolveOverlayCopyText,
  type DisplayInfo,
} from '../shared/suggestion-overlay';

const primaryDisplay: DisplayInfo = {
  id: 1,
  bounds: { x: 0, y: 0, width: 1440, height: 900 },
  workArea: { x: 0, y: 25, width: 1440, height: 835 },
  scaleFactor: 2,
};

const rightSecondaryDisplay: DisplayInfo = {
  id: 2,
  bounds: { x: 1440, y: 0, width: 1920, height: 1080 },
  workArea: { x: 1440, y: 0, width: 1920, height: 1040 },
  scaleFactor: 1,
};

const leftSecondaryDisplay: DisplayInfo = {
  id: 3,
  bounds: { x: -1280, y: 0, width: 1280, height: 800 },
  workArea: { x: -1280, y: 0, width: 1280, height: 760 },
  scaleFactor: 2,
};

describe('computeOverlayLayout', () => {
  it('falls back to top-right of primary workArea when target is absent', () => {
    const layout = computeOverlayLayout(
      null,
      [primaryDisplay, rightSecondaryDisplay],
      primaryDisplay,
      { width: 340, height: 180 },
    );

    expect(layout.isFallback).toBe(true);
    expect(layout.placement).toBe('fallback');
    expect(layout.displayId).toBe(primaryDisplay.id);
    expect(layout.targetRect).toBeNull();
    expect(layout.anchor).toBeNull();
    expect(layout.connector).toBeNull();
    expect(layout.card).toEqual({
      x: 1440 - 340 - DEFAULT_OVERLAY_MARGIN,
      y: 25 + DEFAULT_OVERLAY_MARGIN,
      width: 340,
      height: 180,
    });
  });

  it('places card to the right of a logical target rect with a connector line', () => {
    const layout = computeOverlayLayout(
      {
        target_rect: {
          x: 200,
          y: 300,
          width: 240,
          height: 60,
          coordinate_space: 'logical',
        },
      },
      [primaryDisplay],
      primaryDisplay,
      { width: 320, height: 160 },
    );

    expect(layout.isFallback).toBe(false);
    expect(layout.placement).toBe('right');
    expect(layout.targetRect).toEqual({
      x: 200,
      y: 300,
      width: 240,
      height: 60,
    });
    expect(layout.card.x).toBe(200 + 240 + DEFAULT_OVERLAY_GAP);
    expect(layout.connector).not.toBeNull();
    expect(layout.connector!.from.x).toBe(440);
    expect(layout.connector!.to.x).toBe(layout.card.x - 6);
    expect(layout.connector!.elbow!.x).toBeGreaterThan(440);
    expect(layout.connector!.elbow!.x).toBeLessThan(layout.connector!.to.x);
  });

  it('maps targets on a secondary display with negative x coordinates and clamps inside workArea', () => {
    const layout = computeOverlayLayout(
      {
        target_rect: {
          x: -220,
          y: 680,
          width: 180,
          height: 50,
          coordinate_space: 'logical',
        },
      },
      [leftSecondaryDisplay, primaryDisplay, rightSecondaryDisplay],
      primaryDisplay,
      { width: 340, height: 180 },
    );

    expect(layout.displayId).toBe(leftSecondaryDisplay.id);
    expect(layout.windowBounds).toEqual(leftSecondaryDisplay.bounds);
    // -220 - (-1280) = 1060 local x
    expect(layout.targetRect).toEqual({
      x: 1060,
      y: 680,
      width: 180,
      height: 50,
    });
    // Near right edge -> switches to left side
    expect(layout.placement).toBe('left');
    expect(layout.connector!.from.x).toBe(1060);
    expect(layout.connector!.to.x).toBeLessThan(1060);
    expect(layout.card.x + layout.card.width).toBeLessThanOrEqual(
      leftSecondaryDisplay.workArea.width - DEFAULT_OVERLAY_MARGIN,
    );
    expect(layout.card.y + layout.card.height).toBeLessThanOrEqual(
      leftSecondaryDisplay.workArea.height - DEFAULT_OVERLAY_MARGIN,
    );
    expect(layout.card.y).toBeGreaterThanOrEqual(DEFAULT_OVERLAY_MARGIN);
  });

  it('maps normalized [0..1] coordinates onto the display matching display_bounds', () => {
    const layout = computeOverlayLayout(
      {
        target_rect: {
          x: 0.5,
          y: 0.25,
          width: 0.2,
          height: 0.1,
          normalized: true,
        },
        display_bounds: {
          x: 1440,
          y: 0,
          width: 1920,
          height: 1080,
          scale_factor: 1,
        },
      },
      [primaryDisplay, rightSecondaryDisplay],
      primaryDisplay,
      { width: 320, height: 160 },
    );

    expect(layout.displayId).toBe(rightSecondaryDisplay.id);
    expect(layout.targetRect).toEqual({
      x: 960,
      y: 270,
      width: 384,
      height: 108,
    });
    expect(layout.placement).toBe('right');
  });

  it('converts physical pixel coordinates using display scaleFactor (HiDPI)', () => {
    const layout = computeOverlayLayout(
      {
        target_rect: {
          x: 400,
          y: 600,
          width: 500,
          height: 120,
          coordinate_space: 'physical',
        },
        display_bounds: {
          x: 0,
          y: 0,
          width: 2880,
          height: 1800,
          scale_factor: 2,
        },
      },
      [primaryDisplay, rightSecondaryDisplay],
      primaryDisplay,
      { width: 340, height: 180 },
    );

    expect(layout.displayId).toBe(primaryDisplay.id);
    expect(layout.targetRect).toEqual({
      x: 200,
      y: 300,
      width: 250,
      height: 60,
    });
  });

  it('supports anchor-only targets without a target_rect', () => {
    const layout = computeOverlayLayout(
      {
        anchor: { x: 0.1, y: 0.5, normalized: true },
      },
      [primaryDisplay],
      primaryDisplay,
      { width: 320, height: 160 },
    );

    expect(layout.isFallback).toBe(false);
    expect(layout.targetRect).toBeNull();
    expect(layout.anchor).toEqual({ x: 144, y: 450 });
    expect(layout.connector?.from).toEqual(layout.anchor);
  });

  it.each([
    [100, 'bottom', 140],
    [750, 'top', 750],
  ] as const)(
    'keeps the arrow on the nearest vertical edge at y=%i',
    (y, side, tipY) => {
      const layout = computeOverlayLayout(
        { target_rect: { x: 120, y, width: 1200, height: 40 } },
        [primaryDisplay],
        primaryDisplay,
      );
      expect(layout.placement).toBe(side);
      expect(layout.connector?.from).toEqual({ x: 720, y: tipY });
      expect(layout.connector?.to.y).toBe(
        side === 'bottom' ? layout.card.y : layout.card.y + layout.card.height,
      );
    },
  );

  it('omits a reversed arrow when the target fills the work area', () => {
    const layout = computeOverlayLayout(
      { target_rect: primaryDisplay.workArea },
      [primaryDisplay],
      primaryDisplay,
    );
    expect(layout.connector).toBeNull();
  });

  it('uses a smaller gap when that keeps the entire subject visible', () => {
    const subject = { x: 260, y: 200, width: 900, height: 405 };
    const layout = computeOverlayLayout(
      { target_rect: subject },
      [primaryDisplay],
      primaryDisplay,
      { width: 340, height: 180 },
      { backgroundCost: (card) => (card.x >= subject.x ? 0.9 : 0) },
    );
    expect(layout.placement).toBe('bottom');
    expect(layout.card.y).toBeGreaterThanOrEqual(
      subject.y + subject.height + 12,
    );
    expect(layout.card.y).toBeLessThan(
      subject.y + subject.height + DEFAULT_OVERLAY_GAP,
    );
    expect(layout.connector?.from.y).toBe(subject.y + subject.height);
  });

  it('moves away from the cursor and uses display-local boxes to score clutter', () => {
    const subject = { x: -747, y: 290, width: 110, height: 60 };
    const cursor = { x: -400, y: 320 };
    const backgroundCost = jest.fn((card) =>
      card.x + card.width < 533 ? 0 : 0.9,
    );
    const layout = computeOverlayLayout(
      { target_rect: subject },
      [primaryDisplay, leftSecondaryDisplay],
      primaryDisplay,
      { width: 320, height: 140 },
      { cursor, backgroundCost },
    );
    expect(layout.displayId).toBe(leftSecondaryDisplay.id);
    expect(layout.placement).toBe('left');
    expect(layout.card.x + layout.card.width).toBeLessThan(
      subject.x - leftSecondaryDisplay.bounds.x,
    );
    expect(backgroundCost).toHaveBeenCalledWith(layout.card);
  });

  it('protects the pointer even when the lowest-density corner is under it', () => {
    const layout = computeOverlayLayout(
      null,
      [primaryDisplay],
      primaryDisplay,
      { width: 340, height: 180 },
      {
        cursor: { x: 1405, y: 65 },
        backgroundCost: (card) => (card.x > 700 && card.y < 100 ? 0 : 1),
      },
    );
    expect(layout.connector).toBeNull();
    expect(
      layout.card.x + layout.card.width < 1349 || layout.card.y > 121,
    ).toBe(true);
  });

  it('keeps the overlay inside a work area smaller than the requested card', () => {
    const small = {
      ...primaryDisplay,
      workArea: { x: 0, y: 25, width: 180, height: 112 },
    };
    const layout = computeOverlayLayout(null, [small], small, {
      width: 320,
      height: 140,
    });
    expect(layout.card).toEqual({ x: 16, y: 41, width: 148, height: 80 });
  });

  it('does not point to an arbitrary edge for out-of-range model coordinates', () => {
    const layout = computeOverlayLayout(
      {
        target_rect: {
          x: 0.8,
          y: 0.2,
          width: 0.4,
          height: 0.1,
          normalized: true,
        },
        anchor: { x: 455, y: 201, coordinate_space: 'normalized' },
      },
      [primaryDisplay],
      primaryDisplay,
    );
    expect(layout.isFallback).toBe(true);
    expect(layout.connector).toBeNull();
  });
});

describe('overlay shared helpers', () => {
  it('resolves copyText preferring explicit copyText, then fenced code, then message', () => {
    expect(
      resolveOverlayCopyText({
        copyText: 'explicit snippet',
        message: 'Try ```bash\nnpm test\n```',
      }),
    ).toBe('explicit snippet');

    expect(
      resolveOverlayCopyText({
        message: 'Run this command:\n```bash\nuv run pytest -q\n```',
      }),
    ).toBe('uv run pytest -q');

    expect(
      resolveOverlayCopyText({
        message: 'Plain suggestion text.',
      }),
    ).toBe('Plain suggestion text.');
  });

  it('extracts spatial target from multiple fallback sources', () => {
    expect(extractSpatialTarget(null, undefined)).toBeNull();
    expect(
      extractSpatialTarget(
        { display_bounds: { x: 0, y: 0, width: 1440, height: 900 } },
        { anchor: { x: 100, y: 200 } },
      ),
    ).toEqual({
      anchor: { x: 100, y: 200 },
      display_bounds: { x: 0, y: 0, width: 1440, height: 900 },
    });
  });
});
