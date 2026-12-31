import type { MenuItemConstructorOptions } from 'electron';
import { COCO_NAVIGATION } from '../shared/coco-navigation';

export function cocoNavigationItems(
  actions: Record<(typeof COCO_NAVIGATION)[number]['channel'], () => void>,
): MenuItemConstructorOptions[] {
  return COCO_NAVIGATION.map(({ label, channel }) => ({
    label,
    click: actions[channel],
  }));
}

export function avatarRecoveryItems(
  hidden: boolean,
  showAvatar: () => void,
): MenuItemConstructorOptions[] {
  return hidden ? [{ label: 'Show Coco', click: showAvatar }] : [];
}

type Point = { x: number; y: number };
type Size = { width: number; height: number };
type Area = Point & Size;

const MENU_SCREEN_MARGIN = 4;

/**
 * Align to the visible avatar when opening, flipping below near the top edge.
 */
export function placeAvatarMenu(
  footprint: Point & { size: number },
  menu: Size,
  workArea: Area,
): Point & { below: boolean } {
  const minY = workArea.y + MENU_SCREEN_MARGIN;
  const maxY = workArea.y + workArea.height - MENU_SCREEN_MARGIN - menu.height;
  const minX = workArea.x + MENU_SCREEN_MARGIN;
  const maxX = workArea.x + workArea.width - MENU_SCREEN_MARGIN - menu.width;
  const above = footprint.y - 12 - menu.height;
  const below = above < minY;
  const y = below ? footprint.y + footprint.size + 12 : above;
  const x = footprint.x + footprint.size - menu.width;
  return {
    x: Math.max(minX, Math.min(x, maxX)),
    y: Math.max(minY, Math.min(y, maxY)),
    below,
  };
}
