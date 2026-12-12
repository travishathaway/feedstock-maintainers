import { pushState } from '$app/navigation';
import { page } from '$app/state';

/**
 * Tabs addressable as `?tab=<id>`, the first id being the default (no parameter).
 *
 * Switching tabs (`openTab`) adds a history entry with `pushState`, without a navigation, so Back
 * returns to the previous tab; filters within a tab replace their entry instead (see
 * url-state.ts). Pages read the tab with `currentTab` in an effect: effects only run in the
 * browser, which keeps prerendering away from the query string.
 */
export function parseTab<T extends string>(search: string, tabs: readonly T[]): T {
	const value = new URLSearchParams(search).get('tab');
	return tabs.find((tab) => tab === value) ?? tabs[0];
}

/**
 * The tab in the address bar, re-read inside an effect whenever history moves: a tab switch,
 * Back/Forward or a navigation. It reads `location` because `page.url` keeps the address the
 * page was loaded at through `pushState` and the Back/Forward between those entries; SvelteKit
 * signals those moves through `page.state`, a new object each time, so this depends on that.
 */
export function currentTab<T extends string>(tabs: readonly T[]): T {
	void page.state;
	return parseTab(location.search, tabs);
}

/** Open the tab at `href` (its address, possibly with its filters) as a new history entry. */
export function openTab(href: string | URL): void {
	const next = new URL(href, location.href);
	if (next.href !== location.href) pushState(next, {});
}

/** `url` with `?tab=` set for `tab` (or removed for the default tab). */
export function tabHref<T extends string>(url: URL, tab: T, tabs: readonly T[]): URL {
	const next = new URL(url);
	if (tab === tabs[0]) next.searchParams.delete('tab');
	else next.searchParams.set('tab', tab);
	return next;
}
