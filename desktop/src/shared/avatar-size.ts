/** Diameter of the visible mark in screen points, independent of display DPI. */
export const AVATAR_SIZE = { min: 28, max: 128, default: 52 } as const;

export function avatarSize(value: unknown): number {
  if (typeof value !== 'number' || !Number.isFinite(value))
    return AVATAR_SIZE.default;
  return Math.max(
    AVATAR_SIZE.min,
    Math.min(AVATAR_SIZE.max, Math.round(value)),
  );
}

// The grip travels half the change in diameter on each axis. Project onto
// the diagonal so either horizontal or vertical drags also feel natural.
export function draggedAvatarSize(start: number, dx: number, dy: number) {
  return avatarSize(start + dx + dy);
}
