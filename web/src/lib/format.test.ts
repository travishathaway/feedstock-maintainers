import { describe, expect, it } from 'vitest';
import { formatNumber, formatPercent, spdxLicenseUrl } from './format';

describe('formatNumber', () => {
	it('groups thousands using the runtime locale', () => {
		expect(formatNumber(1234567)).toBe((1234567).toLocaleString());
		expect(formatNumber(0)).toBe('0');
	});
});

describe('formatPercent', () => {
	it('appends a percent sign', () => {
		expect(formatPercent(81.7)).toBe(`${(81.7).toLocaleString()}%`);
		expect(formatPercent(0)).toBe('0%');
	});
});

describe('spdxLicenseUrl', () => {
	it('links single SPDX identifiers to spdx.org', () => {
		expect(spdxLicenseUrl('MIT')).toBe('https://spdx.org/licenses/MIT.html');
		expect(spdxLicenseUrl('Apache-2.0')).toBe('https://spdx.org/licenses/Apache-2.0.html');
	});

	it('does not link compound expressions', () => {
		expect(spdxLicenseUrl('MIT OR Apache-2.0')).toBeNull();
		expect(spdxLicenseUrl('GPL-2.0-only AND MIT')).toBeNull();
	});

	it('does not link custom LicenseRef-* references', () => {
		expect(spdxLicenseUrl('LicenseRef-Proprietary')).toBeNull();
	});

	it('URL-encodes the identifier', () => {
		expect(spdxLicenseUrl('GPL-2.0+')).toBe('https://spdx.org/licenses/GPL-2.0%2B.html');
	});
});
