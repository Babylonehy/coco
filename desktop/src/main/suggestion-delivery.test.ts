import { createSuggestionDelivery } from './suggestion-delivery';
import type { InstantSuggestion } from '../renderer/components/observation-types';

const value: InstantSuggestion = {
  kind: 'content',
  title: 'Check input',
  body: 'Convert minutes to an integer.',
  copyText: '',
};

it('sends a single preview per action even when the surface or formatting changes', () => {
  const gate = createSuggestionDelivery();
  expect(gate.claim(gate.begin(), value, true, true, 0)).toBe('overlay');
  const same = { ...value, body: '**Convert** minutes to an integer!' };
  expect(gate.claim(gate.begin(), same, false, false, 1)).toBeNull();
  expect(gate.claim(gate.begin(), value, false, true, 599999)).toBeNull();
  expect(gate.claim(gate.begin(), value, false, true, 600000)).toBe(
    'notification',
  );
});

it('keeps different actions under the same title and deduplicates identical snippets', () => {
  const gate = createSuggestionDelivery();
  const a = { ...value, copyText: 'minutes = int(input())' };
  expect(gate.claim(gate.begin(), a, false, false)).toBe('avatar');
  expect(
    gate.claim(gate.begin(), { ...a, title: 'Parse the text' }, true, false),
  ).toBeNull();
  expect(
    gate.claim(
      gate.begin(),
      { ...a, copyText: 'minutes = float(input())' },
      true,
      false,
    ),
  ).toBe('overlay');
});

it('ignores older responses after delivery or suspension without starving slower requests', () => {
  const gate = createSuggestionDelivery();
  const earlier = gate.begin();
  const current = gate.begin();
  const pending = gate.begin();
  expect(gate.claim(current, value, true, false)).toBe('overlay');
  const change = { ...value, body: 'Set the timer' };
  expect(gate.claim(earlier, change, true, false)).toBeNull();
  gate.cancelPending();
  expect(gate.claim(pending, change, true, false)).toBeNull();
  expect(gate.claim(gate.begin(), change, true, false)).toBe('overlay');
});

it('limits retained actions', () => {
  const gate = createSuggestionDelivery();
  for (let i = 0; i < 65; i += 1) {
    expect(
      gate.claim(gate.begin(), { ...value, body: String(i) }, true, false),
    ).toBe('overlay');
  }
  expect(gate.claim(gate.begin(), { ...value, body: '0' }, true, false)).toBe(
    'overlay',
  );
});
