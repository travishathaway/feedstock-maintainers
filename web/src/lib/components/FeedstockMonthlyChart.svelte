<script lang="ts">
	import MultiSelect, { type ObjectOption } from 'svelte-multiselect';
	import BarChart from '$lib/components/BarChart.svelte';
	import StackedBarChart from '$lib/components/StackedBarChart.svelte';
	import { assignSelectionColors, MAX_COMPARED, type StackSeries } from '$lib/feedstock-series';
	import { formatNumber } from '$lib/format';
	import { scoreText } from '$lib/search';
	import type { FeedstockMonthlySeries } from '$lib/site-data';

	/** A monthly series for all of a maintainer's feedstocks combined, with a picker beneath it
	 *  for comparing individual feedstocks: with none picked it shows the combined total as
	 *  plain bars; with some picked, it stacks just those. The picker's chips are the legend:
	 *  each carries its series colour, name and total, so identity never rests on colour alone. */
	interface Props {
		/** Formatted month labels, one per value. */
		labels: string[];
		/** The combined value per month. */
		totals: number[];
		/** Every feedstock's share of `totals`, largest first; the picker's options. */
		byFeedstock: FeedstockMonthlySeries[];
		/** Each feedstock's package names, so typing a package name finds its feedstock. */
		packagesByFeedstock?: ReadonlyMap<string, string[]>;
		/** Names the value in tooltips, e.g. "Downloads". */
		label: string;
		/** Abbreviate large numbers (1.2M). */
		compact?: boolean;
		/** Unique id for the picker's input, so its label points at it. */
		id: string;
		/** Accessible description of the combined chart; " by feedstock" is appended when stacked. */
		ariaLabel: string;
	}

	let {
		labels,
		totals,
		byFeedstock,
		packagesByFeedstock = new Map(),
		label,
		compact = false,
		id,
		ariaLabel
	}: Props = $props();

	// The picker's options: a feedstock, its total over the chart (shown beside its name) and the
	// packages it builds (searched too).
	type FeedstockOption = ObjectOption & { label: string; total: number; packages: string[] };

	const compactFormat = new Intl.NumberFormat(undefined, { notation: 'compact' });
	const format = (value: number) => (compact ? compactFormat.format(value) : formatNumber(value));
	const sum = (values: number[]) => values.reduce((total, value) => total + value, 0);

	const options = $derived(
		byFeedstock.map(
			(s): FeedstockOption => ({
				label: s.feedstock,
				total: sum(s.monthly),
				packages: (packagesByFeedstock.get(s.feedstock) ?? []).filter((pkg) => pkg !== s.feedstock)
			})
		)
	);

	// The site's own matching (as in the Feedstocks tab filter) rather than the widget's fuzzy
	// default, which matches scattered letters: a feedstock matches by its name or any package.
	let searchText = $state('');
	const query = $derived(searchText.trim().toLowerCase());
	const matches = (option: FeedstockOption, q: string) =>
		scoreText(option.label, q) !== null || option.packages.some((pkg) => scoreText(pkg, q) !== null);
	/** The packages through which `option` matched, when its own name didn't. */
	const matchedPackages = (option: FeedstockOption) =>
		query && scoreText(option.label, query) === null
			? option.packages.filter((pkg) => scoreText(pkg, query) !== null)
			: [];
	const monthlyByName = $derived(new Map(byFeedstock.map((s) => [s.feedstock, s.monthly])));

	let selected = $state<FeedstockOption[]>([]);
	let colors = new Map<string, string>();
	const selectedColors = $derived.by(() => {
		colors = assignSelectionColors(
			selected.map((option) => option.label),
			colors
		);
		return colors;
	});

	// Largest first, so the biggest segment sits at the bottom of each bar.
	const series = $derived(
		[...selected]
			.sort((a, b) => b.total - a.total)
			.map(
				(option): StackSeries => ({
					label: option.label,
					values: monthlyByName.get(option.label) ?? [],
					color: selectedColors.get(option.label) ?? '#6c757d'
				})
			)
	);
</script>

{#if series.length > 0}
	<StackedBarChart {labels} {series} {label} {compact} ariaLabel="{ariaLabel} by feedstock" />
{:else}
	<BarChart {labels} values={totals} {label} {compact} {ariaLabel} />
{/if}

<div class="mt-3">
	<label class="form-label small text-body-secondary mb-1" for={id}>Compare feedstocks</label>
	<MultiSelect
		{id}
		bind:selected
		bind:searchText
		{options}
		filterFunc={(option, text) => {
			const q = text.trim().toLowerCase();
			return !q || matches(option as FeedstockOption, q);
		}}
		key={(option) => (option as FeedstockOption).label}
		maxSelect={MAX_COMPARED}
		expandIconPosition="right"
		maxSelectMsg={(current, max) => `${current} of ${max}`}
		placeholder="All feedstocks combined; type to pick some"
		outerDivClass="feedstock-picker"
		ulSelectedClass="ps-0 mb-0"
		ulOptionsClass="ps-0 mb-0"
		--sms-active-color="var(--bs-primary)"
		--sms-border="var(--bs-border-width) solid var(--bs-border-color)"
		--sms-focus-border="var(--bs-border-width) solid var(--bs-primary)"
		--sms-border-radius="var(--bs-border-radius)"
		--sms-bg="var(--bs-body-bg)"
		--sms-options-bg="var(--bs-body-bg)"
		--sms-min-height="calc(1.5em + 0.5rem + 2px)"
		--sms-padding="0.125rem 0.5rem"
		--sms-font-size="0.875rem"
		--sms-selected-bg="var(--bs-tertiary-bg)"
		--sms-selected-li-padding="0 0.25rem 0 0.5rem"
		--sms-li-active-bg="var(--bs-primary-bg-subtle)"
	>
		{#snippet children({ option, type })}
			{@const item = option as FeedstockOption}
			{#if type === 'selected'}
				<span class="d-inline-flex align-items-center gap-1">
					<span class="swatch" style="background-color: {selectedColors.get(item.label)}"></span>
					{item.label}
					<span class="text-body-secondary">{format(item.total)}</span>
				</span>
			{:else}
				{@const via = matchedPackages(item)}
				<span class="d-flex justify-content-between gap-3 w-100">
					<span>
						{item.label}
						{#if via.length > 0}<span class="text-body-secondary small">({via.join(', ')})</span>{/if}
					</span>
					<span class="text-body-secondary">{format(item.total)}</span>
				</span>
			{/if}
		{/snippet}
	</MultiSelect>
</div>

<style>
	.swatch {
		display: inline-block;
		width: 0.75rem;
		height: 0.75rem;
		border-radius: 2px;
		flex-shrink: 0;
	}

	:global(.feedstock-picker) {
		width: 100%;
	}
</style>
