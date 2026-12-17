/**
 * Save `data` in the browser as a pretty-printed JSON file called `filename`.
 *
 * Built from data the page already holds rather than by linking to the file under /data/: a
 * link's `download` attribute is ignored for other origins, and the data may be served from one
 * (VITE_SITE_BASE_URL). Browser only.
 */
export function downloadJson(filename: string, data: unknown): void {
	const blob = new Blob([`${JSON.stringify(data, null, 2)}\n`], { type: 'application/json' });
	const url = URL.createObjectURL(blob);
	const link = document.createElement('a');
	link.href = url;
	link.download = filename;
	document.body.append(link);
	link.click();
	link.remove();
	// Revoked on the next task, not at once: the browser may start the download asynchronously.
	setTimeout(() => URL.revokeObjectURL(url), 0);
}
