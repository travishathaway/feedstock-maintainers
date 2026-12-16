export function formatNumber(value: number): string {
	return value.toLocaleString();
}

/**
 * An ISO timestamp as a date and time in the viewer's own timezone, with the zone named so it
 * is unambiguous (e.g. "Dec 11, 2026, 11:01 PM GMT+4"). For hover tooltips next to relative
 * times, which also count days in the viewer's timezone.
 */
export function formatLocalDateTime(iso: string): string {
	return new Date(iso).toLocaleString(undefined, {
		year: 'numeric',
		month: 'short',
		day: 'numeric',
		hour: 'numeric',
		minute: '2-digit',
		timeZoneName: 'short'
	});
}

export function formatPercent(value: number): string {
	return `${value.toLocaleString()}%`;
}

// A license value can be a single SPDX identifier (e.g. "MIT", "Apache-2.0"), but recipes
// sometimes declare a compound SPDX expression (e.g. "MIT OR Apache-2.0") or a "LicenseRef-*"
// custom reference -- neither of those has its own page on spdx.org, so only single identifiers
// are linked.
export function spdxLicenseUrl(license: string): string | null {
	if (/\s/.test(license) || license.startsWith('LicenseRef-')) {
		return null;
	}
	return `https://spdx.org/licenses/${encodeURIComponent(license)}.html`;
}
