import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { defineConfig, devices } from '@playwright/test';

const PORT = 4173;

// The e2e suite always runs against a real, live dataset (never checked-in fixtures): build it
// from the latest update.yml artifact first with `pixi run site-data` (CLI: `fsm fetch
// site-data`, then `fsm generate site-data`). Checked
// here, at config load, so a missing dataset fails fast instead of as a confusing build error.
const dataDir = join(import.meta.dirname, 'static', 'data');
for (const file of ['maintainer-overview.json', 'package-overview.json', 'search-index.json']) {
	if (!existsSync(join(dataDir, file))) {
		throw new Error(
			`Missing ${join(dataDir, file)}.\n` +
				'The e2e tests run against live site data. Fetch and generate it first with:\n' +
				'  pixi run site-data     (from the repository root)\n'
		);
	}
}

export default defineConfig({
	testDir: 'e2e',
	fullyParallel: true,
	forbidOnly: !!process.env.CI,
	retries: process.env.CI ? 1 : 0,
	reporter: process.env.CI ? [['github'], ['html', { open: 'never' }]] : 'list',
	use: {
		baseURL: `http://localhost:${PORT}`,
		// Numbers are formatted with toLocaleString(); pin the locale so the tests can too.
		locale: 'en-US',
		trace: 'on-first-retry'
	},
	projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
	// Test the production build (prerendered, as deployed) rather than the dev server.
	webServer: {
		command: `pnpm build && pnpm preview --port ${PORT} --strictPort`,
		url: `http://localhost:${PORT}`,
		reuseExistingServer: !process.env.CI,
		timeout: 600_000
	}
});
