import { describe, expect, it } from 'vitest';
import { CATEGORICAL_COLORS } from './color';
import { assignSelectionColors, MAX_COMPARED } from './feedstock-series';

const [first, second, third] = CATEGORICAL_COLORS;

describe('assignSelectionColors', () => {
	it('assigns slots in order of selection', () => {
		const colors = assignSelectionColors(['a', 'b'], new Map());
		expect([...colors]).toEqual([
			['a', first],
			['b', second]
		]);
	});

	it('keeps a feedstock’s colour when others are removed', () => {
		const before = assignSelectionColors(['a', 'b', 'c'], new Map());
		const after = assignSelectionColors(['c'], before);
		expect(after.get('c')).toBe(third);
	});

	it('gives a new selection the first free slot', () => {
		const before = assignSelectionColors(['a', 'b'], new Map());
		const after = assignSelectionColors(['b', 'd'], before);
		expect(after.get('b')).toBe(second);
		expect(after.get('d')).toBe(first);
	});

	it('never repeats a colour', () => {
		const names = Array.from({ length: MAX_COMPARED + 2 }, (_, i) => `fs${i}`);
		const colors = assignSelectionColors(names, new Map());
		expect(colors.size).toBe(MAX_COMPARED);
		expect(new Set(colors.values()).size).toBe(MAX_COMPARED);
	});
});
