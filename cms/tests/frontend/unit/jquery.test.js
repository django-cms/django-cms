'use strict';

describe('bundled jQuery', function() {
    // An inline handler set through an attribute (e.g. `onfocusin`) is reported as a violation by a
    // Content-Security-Policy without 'unsafe-inline', even if the handler never runs.
    it('does not set inline event handlers while it loads', async () => {
        const originalJQuery = window.jQuery;
        const setAttribute = vi.spyOn(window.Element.prototype, 'setAttribute');
        let names;
        let loadedJQuery;

        try {
            // the query string makes vite evaluate the library again
            await import('../../../static/cms/js/libs/jquery.min.js?reload');
            loadedJQuery = window.jQuery;
            names = setAttribute.mock.calls.map(([name]) => name);
        } finally {
            setAttribute.mockRestore();
            window.jQuery = originalJQuery;
            window.$ = originalJQuery;
        }

        expect(loadedJQuery).not.toBe(originalJQuery);
        expect(names.filter(name => name.startsWith('on'))).toEqual([]);
    });
});
