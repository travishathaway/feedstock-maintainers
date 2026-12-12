import { describe, expect, it, vi } from 'vitest';

// The solver is a WebAssembly module that needs a browser/network; only the pure helpers are
// exercised here.
vi.mock('@conda-org/rattler', () => ({
	Gateway: class {},
	Version: class {},
	simpleSolve: vi.fn()
}));

import { CANDIDATE_PLATFORMS, virtualPackagesForSelection } from './dependency-tree';

const names = (platform: Parameters<typeof virtualPackagesForSelection>[0]) =>
	virtualPackagesForSelection(platform).map((p) => p.packageName).sort();

describe('CANDIDATE_PLATFORMS', () => {
	it('lists noarch first so it is the preferred default', () => {
		expect(CANDIDATE_PLATFORMS[0]).toBe('noarch');
	});
});

describe('virtualPackagesForSelection', () => {
	it('offers linux virtual packages for linux platforms', () => {
		expect(names('linux-64')).toEqual(['__glibc', '__linux', '__unix']);
	});

	it('offers macOS virtual packages for osx platforms', () => {
		expect(names('osx-arm64')).toEqual(['__osx', '__unix']);
	});

	it('offers __win for windows platforms', () => {
		expect(names('win-64')).toEqual(['__win']);
	});

	it('offers every architecture’s virtual packages (deduplicated) for noarch', () => {
		const all = virtualPackagesForSelection('noarch');
		expect(names('noarch')).toEqual(['__glibc', '__linux', '__osx', '__unix', '__win']);
		const keys = all.map((p) => `${p.packageName}-${p.version}`);
		expect(new Set(keys).size).toBe(keys.length);
	});
});
