<script lang="ts">
	import { Bar } from 'svelte-chartjs';
	import {
		Chart as ChartJS,
		CategoryScale,
		LinearScale,
		BarElement,
		Tooltip,
		type ChartOptions
	} from 'chart.js';
	import { readCssColor } from '$lib/color';
	import { formatNumber } from '$lib/format';

	ChartJS.register(CategoryScale, LinearScale, BarElement, Tooltip);

	/** One series of bars in the site's primary colour: categories carry identity through their
	 *  axis labels, so there is no legend. Hovering a bar shows its exact value. */
	interface Props {
		labels: string[];
		values: number[];
		/** Names the value in the tooltip, e.g. "Downloads". */
		label: string;
		horizontal?: boolean;
		/** Abbreviate value-axis ticks (1.2M) for large numbers. */
		compact?: boolean;
		height?: number;
		/** Accessible description of the whole chart. */
		ariaLabel: string;
	}

	let {
		labels,
		values,
		label,
		horizontal = false,
		compact = false,
		height = 240,
		ariaLabel
	}: Props = $props();

	const primaryColor = readCssColor('--bs-primary', '#00695c');
	const gridColor = readCssColor('--bs-border-color-translucent', 'rgba(0, 0, 0, 0.1)');
	const compactFormat = new Intl.NumberFormat(undefined, { notation: 'compact' });

	const data = $derived({
		labels,
		datasets: [
			{
				label,
				data: values,
				backgroundColor: primaryColor,
				borderRadius: 4,
				maxBarThickness: horizontal ? 18 : 28
			}
		]
	});

	const options = $derived.by((): ChartOptions<'bar'> => {
		const valueAxis = {
			beginAtZero: true,
			grid: { color: gridColor },
			border: { display: false },
			ticks: {
				precision: 0,
				callback: (value: string | number) =>
					compact ? compactFormat.format(Number(value)) : formatNumber(Number(value))
			}
		};
		const categoryAxis = { grid: { display: false } };
		return {
			responsive: true,
			maintainAspectRatio: false,
			indexAxis: horizontal ? 'y' : 'x',
			plugins: {
				legend: { display: false },
				tooltip: {
					callbacks: {
						label: (ctx) => `${label}: ${formatNumber(Number(ctx.raw))}`
					}
				}
			},
			scales: horizontal ? { x: valueAxis, y: categoryAxis } : { x: categoryAxis, y: valueAxis }
		};
	});
</script>

<div class="bar-chart" style="height: {height}px" role="img" aria-label={ariaLabel}>
	<Bar {data} {options} />
</div>

<style>
	.bar-chart {
		position: relative;
		width: 100%;
	}
</style>
