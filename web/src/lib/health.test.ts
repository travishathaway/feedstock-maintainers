import { describe, expect, it } from 'vitest';
import {
	HEALTH_COMPONENT_LABELS,
	HEALTH_TIER_BADGE_CLASSES,
	HEALTH_TIER_LABELS,
	describeComponent,
	formatRelativeTime
} from './health';
import type { PackageHealth } from './site-data';

const NOW = new Date('2026-06-15T12:00:00Z');
const daysAgo = (n: number) => new Date(NOW.getTime() - n * 86_400_000).toISOString();

function makeHealth(overrides: Partial<PackageHealth> = {}): PackageHealth {
	return {
		feedstock: 'foo-feedstock',
		score: 80,
		tier: 'active',
		exempt: false,
		last_activity_at: daysAgo(3),
		last_human_activity_at: daysAgo(3),
		components: {
			recency: { value: 3, score: 1, weight: 0.4 },
			maintainers: { value: { listed: 3, active: 2 }, score: 1, weight: 0.3 },
			open_prs: { value: { human: 1, migration: 2 }, score: 0.8, weight: 0.2 },
			issues: { value: 4, score: 0.9, weight: 0.1 }
		},
		exposure: { transitive_dependents: 10, transitive_only_ratio: 0.5, value: 0.3 },
		...overrides
	};
}

describe('formatRelativeTime', () => {
	it('handles null', () => {
		expect(formatRelativeTime(null, NOW)).toBe('unknown');
	});

	it.each([
		[0, 'today'],
		[1, 'yesterday'],
		[2, '2 days ago'],
		[29, '29 days ago'],
		[30, '1 month ago'],
		[75, '2 months ago'],
		[364, '12 months ago'],
		[365, '1 year ago'],
		[800, '2 years ago']
	])('%i days ago -> %s', (days, expected) => {
		expect(formatRelativeTime(daysAgo(days), NOW)).toBe(expected);
	});

	// Local-time constructors so these hold in any timezone the tests run in.
	it('counts calendar days, not elapsed 24-hour periods', () => {
		const local = (d: number, h: number, m = 0) => new Date(2026, 11, d, h, m);
		// 3 days 15 hours earlier, but four calendar days back.
		expect(formatRelativeTime(local(11, 23).toISOString(), local(15, 14))).toBe('4 days ago');
		// Under an hour earlier, but on the previous calendar day.
		expect(formatRelativeTime(local(14, 23, 30).toISOString(), local(15, 0, 15))).toBe(
			'yesterday'
		);
		// Earlier the same calendar day.
		expect(formatRelativeTime(local(15, 0, 5).toISOString(), local(15, 14))).toBe('today');
	});
});

describe('labels', () => {
	it('covers every tier and component', () => {
		const tiers = ['active', 'quiet', 'needs_attention', 'exempt'] as const;
		for (const tier of tiers) {
			expect(HEALTH_TIER_LABELS[tier]).toBeTruthy();
			expect(HEALTH_TIER_BADGE_CLASSES[tier]).toBeTruthy();
		}
		expect(Object.keys(HEALTH_COMPONENT_LABELS).sort()).toEqual(
			['issues', 'maintainers', 'open_prs', 'recency']
		);
	});

	it('uses neutral wording for the lowest tier', () => {
		expect(HEALTH_TIER_LABELS.needs_attention).toBe('Could use attention');
	});
});

describe('describeComponent', () => {
	it('recency: reports missing activity', () => {
		const h = makeHealth();
		h.components.recency.value = null;
		expect(describeComponent('recency', h)).toMatch(/No commits, comments or merged PRs/);
	});

	it('recency: omits the human note when human and overall activity match', () => {
		expect(describeComponent('recency', makeHealth())).not.toMatch(/human activity/);
	});

	it('recency: notes a different last-human-activity date', () => {
		const h = makeHealth({ last_human_activity_at: daysAgo(400) });
		// formatRelativeTime() inside describeComponent uses the real clock, so match loosely.
		expect(describeComponent('recency', h)).toMatch(/Last human activity \d+ years? ago\./);
	});

	it('recency: notes when there is no human activity at all', () => {
		const h = makeHealth({ last_human_activity_at: null });
		expect(describeComponent('recency', h)).toMatch(/No human activity found/);
	});

	it('maintainers: with and without activity data, with pluralisation', () => {
		expect(describeComponent('maintainers', makeHealth())).toBe(
			'3 listed, 2 active in the last 12 months.'
		);
		const h = makeHealth();
		h.components.maintainers.value = { listed: 1, active: null };
		expect(describeComponent('maintainers', h)).toBe(
			'1 listed maintainer (recent activity not collected).'
		);
		h.components.maintainers.value = { listed: 2, active: null };
		expect(describeComponent('maintainers', h)).toMatch(/2 listed maintainers/);
	});

	it('open_prs: defaults missing counts to zero and pluralises', () => {
		const h = makeHealth();
		expect(describeComponent('open_prs', h)).toMatch(/^1 open human PR, 2 bot migrations;/);
		h.components.open_prs.value = {};
		expect(describeComponent('open_prs', h)).toMatch(/^0 open human PRs, 0 bot migrations;/);
	});

	it('issues: pluralises', () => {
		const h = makeHealth();
		expect(describeComponent('issues', h)).toMatch(/^4 open issues/);
		h.components.issues.value = 1;
		expect(describeComponent('issues', h)).toMatch(/^1 open issue /);
	});
});
