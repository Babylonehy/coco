import glance from '../../../assets/glance.png';
import type { PetMood } from './observation-types';
import './GlanceAvatar.css';

export default function PetSprite({ mood }: { mood: PetMood }) {
  const isAwake = mood === 'idle' || mood === 'dormant';

  return (
    <img
      id="pet-image"
      src={glance}
      alt="Desktop Pet"
      draggable={false}
      className={`pet-image glance-avatar${isAwake ? ' pet-image-awake' : ''}`}
      data-mood={mood}
    />
  );
}
