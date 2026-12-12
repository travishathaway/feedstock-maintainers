import { describe, expect, it } from 'vitest';
import { renderInlineMarkdown, renderMarkdown } from './markdown';

describe('renderMarkdown', () => {
	it('renders basic markdown', () => {
		const html = renderMarkdown('Some **bold** and `code`.');
		expect(html).toContain('<strong>bold</strong>');
		expect(html).toContain('<code>code</code>');
	});

	it('reflows hard-wrapped lines instead of inserting <br>', () => {
		expect(renderMarkdown('one\ntwo')).not.toContain('<br');
	});

	it('flattens every heading level to h5', () => {
		const html = renderMarkdown('# One\n\n## Two\n\n### Three');
		expect(html).not.toMatch(/<h[1-4]/);
		expect(html.match(/<h5>/g)).toHaveLength(3);
	});

	it('opens links in a new tab with rel=noreferrer', () => {
		const html = renderMarkdown('[x](https://example.org)');
		expect(html).toContain('href="https://example.org"');
		expect(html).toContain('target="_blank"');
		expect(html).toContain('rel="noreferrer"');
	});

	it('strips scripts, event handlers and javascript: URLs', () => {
		// Blank lines keep the raw HTML from swallowing the markdown link into an HTML block.
		const html = renderMarkdown(
			'<script>alert(1)</script>\n\n<img src=x onerror="alert(1)">\n\n[x](javascript:alert(1))'
		);
		expect(html).not.toMatch(/<script/i);
		expect(html).not.toMatch(/onerror/i);
		expect(html).not.toMatch(/javascript:/i);
	});

	it('strips disallowed tags but keeps their text', () => {
		const html = renderMarkdown('<div><span>hello</span></div>');
		expect(html).not.toMatch(/<div|<span/);
		expect(html).toContain('hello');
	});
});

describe('renderInlineMarkdown', () => {
	it('does not wrap in a paragraph', () => {
		const html = renderInlineMarkdown('A *nice* summary');
		expect(html).toBe('A <em>nice</em> summary');
	});
});
