import { replaceState } from '$app/navigation';
import { page } from '$app/state';
import { untrack } from 'svelte';

/**
 * Filter state kept in the query string so a filtered view can be linked to, e.g.
 * `?tab=feedstocks&health=active&sole=1`.
 *
 * `defaults` gives every parameter's name, type and default. A value equal to its default is
 * left out of the URL, so an unfiltered view keeps a clean address. Booleans are written as
 * `1`. Like the tabs (see tabs.ts), prerendered pages read the URL from `location` in the browser
 * and write it back with `replaceState`, which adds no history entry.
 */
export type ParamValues = Record<string, string | boolean>;

/** Allowed values per string parameter; anything else in the URL falls back to the default. */
export type ParamChoices<T extends ParamValues> = { [K in keyof T]?: readonly string[] };

export function parseParams<T extends ParamValues>(
	search: string,
	defaults: T,
	choices: ParamChoices<T> = {}
): T {
	const params = new URLSearchParams(search);
	const result: ParamValues = { ...defaults };
	for (const key of Object.keys(defaults)) {
		const raw = params.get(key);
		if (raw === null) continue;
		if (typeof defaults[key] === 'boolean') result[key] = raw === '1' || raw === 'true';
		else if (choices[key]?.includes(raw) ?? true) result[key] = raw;
	}
	return result as T;
}

/** `url` with each parameter set to its value, or removed where it equals its default. */
export function withParams<T extends ParamValues>(url: URL, values: T, defaults: T): URL {
	const next = new URL(url);
	for (const key of Object.keys(defaults)) {
		const value = values[key];
		if (value === defaults[key]) next.searchParams.delete(key);
		else next.searchParams.set(key, value === true ? '1' : String(value));
	}
	// URLSearchParams escapes commas, but they are valid in a query string and read back the
	// same; keep them literal so list values stay readable (`hide=draft,migration`).
	next.search = next.search.replace(/%2C/gi, ',');
	return next;
}

/** The parameters in the current URL. Browser only; the defaults anywhere else. */
export function readParams<T extends ParamValues>(defaults: T, choices: ParamChoices<T> = {}): T {
	if (typeof location === 'undefined') return { ...defaults };
	return parseParams(location.search, defaults, choices);
}

/** Record `values` in the current URL without a navigation or a new history entry. */
export function writeParams<T extends ParamValues>(values: T, defaults: T): void {
	if (typeof location === 'undefined') return;
	const next = withParams(new URL(location.href), values, defaults);
	// Untracked: an effect calling this must rerun only for its own values. `replaceState` reads
	// `page.url` and `page.state`, which Back changes; depending on them would rerun the effect
	// then and write this tab's filters onto the entry popped to.
	if (next.href !== location.href) untrack(() => replaceState(next, page.state));
}
