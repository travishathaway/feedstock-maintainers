import { describe, expect, it } from 'vitest';
import { detectFormat, parseEnvironment, specName, toRawUrl } from './env-spec';

describe('toRawUrl', () => {
	it('rewrites GitHub blob URLs to raw.githubusercontent.com', () => {
		expect(toRawUrl('https://github.com/o/r/blob/main/environment.yml')).toBe(
			'https://raw.githubusercontent.com/o/r/main/environment.yml'
		);
	});

	it('rewrites gist URLs to their raw form', () => {
		expect(toRawUrl('https://gist.github.com/someone/abc123')).toBe(
			'https://gist.githubusercontent.com/someone/abc123/raw'
		);
	});

	it('passes other URLs through and trims whitespace', () => {
		expect(toRawUrl('  https://example.org/env.yml ')).toBe('https://example.org/env.yml');
	});

	it('throws on something that is not a URL', () => {
		expect(() => toRawUrl('not a url')).toThrow();
	});
});

describe('detectFormat', () => {
	it('prefers the filename extension', () => {
		expect(detectFormat('anything', 'pixi.toml')).toBe('toml');
		expect(detectFormat('anything', 'ENV.YML')).toBe('yaml');
		expect(detectFormat('anything', 'a.yaml')).toBe('yaml');
	});

	it('sniffs content without a filename', () => {
		expect(detectFormat('[dependencies]\nnumpy = "*"')).toBe('toml');
		expect(detectFormat('name: x\ndependencies:\n  - numpy')).toBe('yaml');
		expect(detectFormat('numpy\npandas')).toBe('specs');
	});
});

describe('specName', () => {
	it.each([
		['numpy', 'numpy'],
		['numpy >=1.2,<2', 'numpy'],
		['numpy>=1.2', 'numpy'],
		['numpy=1.26=py312_0', 'numpy'],
		['conda-forge::numpy', 'numpy'],
		['  scipy  ', 'scipy'],
		['pkg[version=">=1"]', 'pkg']
	])('%s -> %s', (spec, name) => {
		expect(specName(spec)).toBe(name);
	});
});

describe('parseEnvironment', () => {
	it('parses a plain list of specs, dropping comments, bullets and blanks', async () => {
		const env = await parseEnvironment('# comment\nnumpy\n- pandas >=2  # inline\n\n   scipy\r\n');
		expect(env.specs).toEqual(['numpy', 'pandas >=2', 'scipy']);
		expect(env.channels).toEqual([]);
	});

	it('parses environment.yml and warns about pip dependencies', async () => {
		const env = await parseEnvironment(
			['name: x', 'channels:', '  - conda-forge', 'dependencies:', '  - numpy=1.26', '  - pip:', '    - requests'].join('\n'),
			'environment.yml'
		);
		expect(env.specs).toEqual(['numpy=1.26']);
		expect(env.channels).toEqual(['conda-forge']);
		expect(env.warnings.join(' ')).toMatch(/pip/);
	});

	it('parses pixi.toml dependencies, channels and platforms', async () => {
		const env = await parseEnvironment(
			[
				'[workspace]',
				'channels = ["conda-forge"]',
				'platforms = ["linux-64"]',
				'[dependencies]',
				'numpy = "*"',
				'pandas = ">=2"',
				'scipy = { version = ">=1.10" }',
				'[pypi-dependencies]',
				'requests = "*"'
			].join('\n'),
			'pixi.toml'
		);
		expect(env.specs).toEqual(['numpy', 'pandas >=2', 'scipy >=1.10']);
		expect(env.channels).toEqual(['conda-forge']);
		expect(env.platforms).toEqual(['linux-64']);
		expect(env.warnings.join(' ')).toMatch(/PyPI/);
	});

	it('reads pyproject.toml [tool.pixi] and merges feature tables with a warning', async () => {
		const env = await parseEnvironment(
			[
				'[tool.pixi.workspace]',
				'channels = ["conda-forge"]',
				'[tool.pixi.dependencies]',
				'python = ">=3.12"',
				'[tool.pixi.feature.dev.dependencies]',
				'pytest = "*"'
			].join('\n'),
			'pyproject.toml'
		);
		expect(env.specs).toEqual(['python >=3.12', 'pytest']);
		expect(env.warnings.join(' ')).toMatch(/feature tables \(dev\)/);
	});
});
