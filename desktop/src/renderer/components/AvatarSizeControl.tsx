import { useId } from 'react';
import { AVATAR_SIZE } from '../../shared/avatar-size';
import './AvatarSizeControl.css';

export default function AvatarSizeControl({
  size,
  setSize,
}: {
  size: number;
  setSize: (size: number) => void;
}) {
  const sliderId = useId();

  return (
    <div className="avatar-size-control">
      <label htmlFor={sliderId}>Avatar size</label>
      <span className="avatar-size-value" aria-hidden="true">
        {size} px
      </span>
      <input
        id={sliderId}
        type="range"
        min={AVATAR_SIZE.min}
        max={AVATAR_SIZE.max}
        step={1}
        value={size}
        aria-valuetext={`${size} pixels`}
        onChange={(event) => setSize(event.currentTarget.valueAsNumber)}
      />
      <button
        type="button"
        className="avatar-size-reset"
        aria-label="Reset avatar size"
        onClick={() => setSize(AVATAR_SIZE.default)}
      >
        Reset
      </button>
    </div>
  );
}
