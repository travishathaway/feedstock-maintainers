import { describe, expect, it } from 'vitest';
import { readCssColor, sequentialInterpolator } from './color';

describe('sequentialInterpolator', () => {
	const ramp = sequentialInterpolator('#1b9e8c');

	it('returns hex colors', () => {
		for (const t of [0, 0.25, 0.5, 1]) expect(ramp(t)).toMatch(/^#[0-9a-f]{6}$/);
	});

	it('gets darker as t increases', () => {
		const lum = (hex: string) => {
			const v = parseInt(hex.slice(1), 16);
			return ((v >> 16) & 255) + ((v >> 8) & 255) + (v & 255);
		};
		expect(lum(ramp(0))).toBeGreaterThan(lum(ramp(0.5)));
		expect(lum(ramp(0.5))).toBeGreaterThan(lum(ramp(1)));
	});

	it('clamps t into [0, 1]', () => {
		expect(ramp(-5)).toBe(ramp(0));
		expect(ramp(5)).toBe(ramp(1));
	});

	it('tolerates an invalid hex without throwing', () => {
		expect(sequentialInterpolator('not-a-color')(0.5)).toMatch(/^#[0-9a-f]{6}$/);
	});
});

describe('readCssColor', () => {
	it('falls back when there is no window (SSR / node)', () => {
		expect(readCssColor('--bs-primary', '#123456')).toBe('#123456');
	});
});
