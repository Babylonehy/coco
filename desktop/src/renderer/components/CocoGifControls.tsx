import type { CSSProperties } from 'react';
import glance from '../../../assets/glance.png';
import './GlanceAvatar.css';
import type { PetMood } from './observation-types';

export const COCO_GIF_IDS = [
  'working',
  'sleepy',
  'waiting',
  'writing',
  'celebrate',
] as const;

export type CocoGifId = (typeof COCO_GIF_IDS)[number];

const COCO_AVATARS: Record<
  CocoGifId,
  { label: string; mood: PetMood | 'celebrate'; frames: number }
> = {
  working: { label: 'Coco Glance working', mood: 'tool', frames: 4 },
  sleepy: { label: 'Coco Glance sleeping', mood: 'sleep', frames: 3 },
  waiting: { label: 'Coco Glance waiting', mood: 'wait', frames: 4 },
  writing: { label: 'Coco Glance writing', mood: 'write', frames: 3 },
  celebrate: { label: 'Coco Glance celebrating', mood: 'celebrate', frames: 1 },
};

export function AnimatedCocoGif({
  id,
  size,
  frameIntervalMs,
}: {
  id: CocoGifId;
  size: number;
  frameIntervalMs?: number;
}) {
  const { label, mood, frames } = COCO_AVATARS[id];
  const style = {
    width: size,
    '--glance-cycle':
      frameIntervalMs === undefined ? undefined : `${frameIntervalMs * frames}ms`,
  } as CSSProperties;

  return (
    <img
      className="glance-avatar glance-avatar-sized"
      data-mood={mood}
      src={glance}
      alt={label}
      draggable={false}
      style={style}
    />
  );
}
