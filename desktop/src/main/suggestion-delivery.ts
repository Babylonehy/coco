import { createHash } from 'crypto';
import type { InstantSuggestion } from '../renderer/components/observation-types';

const WINDOW_MS = 10 * 60_000;
const LIMIT = 64;

function fingerprint(value: string) {
  return createHash('sha256').update(value).digest('hex');
}

function prose(value: string) {
  return value
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[\s*#，。,!?！？.、:：]+/gu, '');
}

// Keep compact fingerprints only. Observation IDs and target coordinates
// change on every check, even if the action is still exactly the same.
export function createSuggestionDelivery() {
  const seen = new Map<string, number>();
  let issued = 0;
  let delivered = 0;

  return {
    begin: () => ++issued,
    cancelPending: () => {
      delivered = issued;
    },
    claim(
      ticket: number,
      value: InstantSuggestion,
      spatial: boolean,
      hidden: boolean,
      now = Date.now(),
    ) {
      if (ticket <= delivered) return null;
      const copy = value.copyText?.trim();
      const detail = value.prompt || value.body || value.title;
      // Keep code case, numbers, operators and whitespace intact. Identical
      // actionable snippets need no second preview under a reworded heading.
      const content =
        copy && copy.length >= 12 && copy !== value.title
          ? copy
          : JSON.stringify([prose(detail), copy]);
      const key = fingerprint(content);
      for (const [id, time] of seen) {
        if (now - time >= WINDOW_MS) seen.delete(id);
      }
      if (seen.has(key)) return null;
      if (seen.size >= LIMIT) seen.delete(seen.keys().next().value!);
      seen.set(key, now);
      delivered = ticket;
      if (spatial) return 'overlay';
      return hidden ? 'notification' : 'avatar';
    },
  };
}
