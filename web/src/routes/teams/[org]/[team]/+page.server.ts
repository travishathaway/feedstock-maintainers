import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import type { EntryGenerator } from './$types';

export const prerender = true;

// Runs only at build time, like the maintainer route: reads the team keys (`org/team`, lower-cased)
// that `pixi run generate-site-data` wrote. Data generated before team pages existed has no index;
// then there are simply no team pages to prerender.
export const entries: EntryGenerator = () => {
	const indexPath = join(process.cwd(), 'static', 'data', 'teams', 'index.json');
	if (!existsSync(indexPath)) return [];
	const keys = JSON.parse(readFileSync(indexPath, 'utf-8')) as string[];
	return keys.map((key) => {
		const [org, team] = key.split('/');
		return { org, team };
	});
};
