import type { PageLoad } from './$types';

// Forwards the page key; the profile JSON itself is fetched client-side in +page.svelte, as on
// maintainer pages.
export const load: PageLoad = ({ params }) => {
	return { key: `${params.org}/${params.team}`.toLowerCase() };
};
