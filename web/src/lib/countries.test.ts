import { describe, expect, it } from 'vitest';
import { EUROPE_ISO_NUMERIC, countryFlagEmoji, summarizeMaintainerCountries } from './countries';

describe('countryFlagEmoji', () => {
	it('builds a flag from an alpha-2 code, case-insensitively', () => {
		expect(countryFlagEmoji('US')).toBe('🇺🇸');
		expect(countryFlagEmoji('de')).toBe('🇩🇪');
	});

	it('returns an empty string for missing or invalid codes', () => {
		expect(countryFlagEmoji(null)).toBe('');
		expect(countryFlagEmoji('')).toBe('');
		expect(countryFlagEmoji('USA')).toBe('');
		expect(countryFlagEmoji('1!')).toBe('');
	});
});

describe('EUROPE_ISO_NUMERIC', () => {
	it('includes European countries and excludes the US and Turkey', () => {
		expect(EUROPE_ISO_NUMERIC.has('276')).toBe(true); // Germany
		expect(EUROPE_ISO_NUMERIC.has('826')).toBe(true); // United Kingdom
		expect(EUROPE_ISO_NUMERIC.has('840')).toBe(false); // United States
		expect(EUROPE_ISO_NUMERIC.has('792')).toBe(false); // Turkey
	});
});

describe('summarizeMaintainerCountries', () => {
	const row = (country: string, iso_numeric: string | null, count: number) => ({
		country,
		iso_numeric,
		iso_alpha2: null,
		count
	});

	it('computes the share outside the US and outside the US + Europe', () => {
		const summary = summarizeMaintainerCountries([
			row('United States', '840', 50),
			row('Germany', '276', 30),
			row('India', '356', 20)
		]);
		expect(summary).toEqual({
			countriesRepresented: 3,
			pctOutsideUs: 50,
			pctOutsideUsEurope: 20
		});
	});

	it('rounds to one decimal place', () => {
		const summary = summarizeMaintainerCountries([row('United States', '840', 2), row('India', '356', 1)]);
		expect(summary.pctOutsideUs).toBe(33.3);
	});

	it('ignores rows without an ISO code when counting Europe', () => {
		const summary = summarizeMaintainerCountries([row('Nowhere', null, 10)]);
		expect(summary.pctOutsideUsEurope).toBe(100);
	});

	it('is all zeros for no data', () => {
		expect(summarizeMaintainerCountries([])).toEqual({
			countriesRepresented: 0,
			pctOutsideUs: 0,
			pctOutsideUsEurope: 0
		});
	});
});
