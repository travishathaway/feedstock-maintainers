// Reads the live site data that `fsm fetch site-data` put in static/data, so tests derive their
// expectations from the very data the site is rendering instead of hard-coding numbers.
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import type {
	MaintainerOverview,
	MaintainerProfile,
	PackageList,
	PackageOverview,
	PackageProfile,
	SearchIndex
} from '../src/lib/site-data';

const DATA_DIR = join(import.meta.dirname, '..', 'static', 'data');

export function readData<T>(relativePath: string): T {
	return JSON.parse(readFileSync(join(DATA_DIR, relativePath), 'utf-8')) as T;
}

export function tryReadData<T>(relativePath: string): T | undefined {
	return existsSync(join(DATA_DIR, relativePath)) ? readData<T>(relativePath) : undefined;
}

/** Same formatting as the site's `formatNumber` (the Playwright locale is pinned to en-US). */
export const n = (value: number): string => value.toLocaleString('en-US');

export const maintainerOverview = () => readData<MaintainerOverview>('maintainer-overview.json');
export const packageOverview = () => readData<PackageOverview>('package-overview.json');
export const searchIndex = () => readData<SearchIndex>('search-index.json');

/** `undefined` when the deployment has no health data yet (the site shows a placeholder). */
export function packageList(): PackageList | undefined {
	const list = tryReadData<PackageList>('package-list.json');
	return list && list.packages?.length > 0 ? list : undefined;
}

/** The profiles that were actually fetched (and so prerendered into the build). */
export const fetchedMaintainers = () => readData<string[]>('maintainers/index.json');
export const fetchedPackages = () => readData<string[]>('packages/index.json');

export const maintainerProfile = (login: string) =>
	readData<MaintainerProfile>(`maintainers/${login}.json`);
export const packageProfile = (name: string) => readData<PackageProfile>(`packages/${name}.json`);

/** The first fetched maintainer profile matching `predicate`, or `undefined`. */
export function findMaintainer(
	predicate: (profile: MaintainerProfile) => boolean
): MaintainerProfile | undefined {
	for (const login of fetchedMaintainers()) {
		const profile = maintainerProfile(login);
		if (predicate(profile)) return profile;
	}
	return undefined;
}

/** The first fetched package profile matching `predicate`, or `undefined`. */
export function findPackage(
	predicate: (profile: PackageProfile) => boolean
): PackageProfile | undefined {
	for (const name of fetchedPackages()) {
		const profile = packageProfile(name);
		if (predicate(profile)) return profile;
	}
	return undefined;
}
