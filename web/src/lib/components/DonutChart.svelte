<script lang="ts" module>
	export interface DonutSlice {
		label: string;
		value: number;
		color: string;
		/** Where this category's rows are listed; its legend entry and segment link there. */
		href?: string;
	}
</script>

<script lang="ts">
	import { Doughnut } from 'svelte-chartjs';
	import { Chart as ChartJS, ArcElement, Tooltip, type ChartOptions } from 'chart.js';
	import { readCssColor } from '$lib/color';
	import { formatNumber } from '$lib/format';

	ChartJS.register(ArcElement, Tooltip);

	/** A part-to-whole donut, one discrete colour per category. The legend beside it names every
	 *  category with its count and share, so identity never rests on colour alone; the total sits
	 *  in the hole. Hovering a segment shows its exact count. Slices with an `href` (and a
	 *  non-zero count) link there from the legend and on a segment click; `onselect` can take
	 *  over a plain click, e.g. to switch tabs in place. */
	interface Props {
		slices: DonutSlice[];
		/** Names the counted thing in the centre and tooltip, e.g. "feedstocks". */
		unit: string;
		size?: number;
		/** Accessible description of the whole chart. */
		ariaLabel: string;
		/** Called for a click on a linked slice's legend entry (with its event) or segment. */
		onselect?: (slice: DonutSlice, event?: MouseEvent) => void;
	}

	let { slices, unit, size = 170, ariaLabel, onselect }: Props = $props();

	const isLinked = (slice: DonutSlice) => slice.href !== undefined && slice.value > 0;

	function selectSegment(index: number) {
		const slice = slices[index];
		if (!slice || !isLinked(slice)) return;
		if (onselect) onselect(slice);
		else location.assign(slice.href!);
	}

	const surfaceColor = readCssColor('--bs-light', '#f8f9fa');
	const total = $derived(slices.reduce((sum, slice) => sum + slice.value, 0));
	const share = (value: number) => (total > 0 ? `${Math.round((value / total) * 100)}%` : '–');

	const data = $derived({
		labels: slices.map((slice) => slice.label),
		datasets: [
			{
				data: slices.map((slice) => slice.value),
				backgroundColor: slices.map((slice) => slice.color),
				// A thin ring in the card's surface colour separates adjacent segments.
				borderColor: surfaceColor,
				borderWidth: 2,
				hoverOffset: 4
			}
		]
	});

	const options = $derived.by(
		(): ChartOptions<'doughnut'> => ({
			responsive: true,
			maintainAspectRatio: false,
			cutout: '62%',
			onClick: (_event, elements) => {
				if (elements.length > 0) selectSegment(elements[0].index);
			},
			onHover: (event, elements) => {
				const target = event.native?.target as HTMLElement | undefined;
				if (target) {
					const linked = elements.length > 0 && isLinked(slices[elements[0].index]);
					target.style.cursor = linked ? 'pointer' : 'default';
				}
			},
			plugins: {
				legend: { display: false },
				tooltip: {
					callbacks: {
						label: (ctx) => ` ${formatNumber(Number(ctx.raw))} ${unit} (${share(Number(ctx.raw))})`
					}
				}
			}
		})
	);
</script>

<div class="d-flex align-items-center gap-4 flex-wrap">
	<div class="donut" style="width: {size}px; height: {size}px" role="img" aria-label={ariaLabel}>
		<Doughnut {data} {options} />
		<div class="donut-center" aria-hidden="true">
			<div class="fw-semibold fs-4 lh-1">{formatNumber(total)}</div>
			<div class="small text-body-secondary">{unit}</div>
		</div>
	</div>
	<ul class="list-unstyled small mb-0 flex-grow-1">
		{#each slices as slice (slice.label)}
			<li class="d-flex align-items-center gap-2 py-1" class:text-body-secondary={slice.value === 0}>
				<span class="swatch" style="background-color: {slice.color}"></span>
				{#if isLinked(slice)}
					<a
						href={slice.href}
						class="flex-grow-1"
						onclick={(event) => onselect?.(slice, event)}>{slice.label}</a
					>
				{:else}
					<span class="flex-grow-1">{slice.label}</span>
				{/if}
				<span class="fw-semibold">{formatNumber(slice.value)}</span>
				<span class="text-body-secondary share">{share(slice.value)}</span>
			</li>
		{/each}
	</ul>
</div>

<style>
	.donut {
		position: relative;
		flex-shrink: 0;
	}

	.donut-center {
		position: absolute;
		inset: 0;
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		pointer-events: none;
	}

	.swatch {
		width: 0.75rem;
		height: 0.75rem;
		border-radius: 2px;
		flex-shrink: 0;
	}

	.share {
		min-width: 2.75rem;
		text-align: right;
	}
</style>
