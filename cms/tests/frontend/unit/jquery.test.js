'use strict';

import bundledJQuery from '../../../static/cms/js/modules/bundled-jquery.js?raw';
import library from '../../../static/cms/js/libs/jquery.min.js?raw';

// Both files are CommonJS modules in the webpack bundles
const load = (source, require) => {
    const module = { exports: {} };

    // eslint-disable-next-line no-new-func
    new Function('module', 'exports', 'require', source)(module, module.exports, require);
    return module.exports;
};

describe('bundled jQuery', function() {
    let $;
    let setAttribute;

    beforeEach(() => {
        setAttribute = vi.spyOn(window.Element.prototype, 'setAttribute');
        $ = load(bundledJQuery, () => load(library));
    });

    afterEach(() => {
        setAttribute.mockRestore();
    });

    // An inline handler set through an attribute (e.g. `onfocusin`) is reported as a violation by a
    // Content-Security-Policy without 'unsafe-inline', even if the handler never runs.
    it('does not set inline event handlers while it loads', () => {
        const names = setAttribute.mock.calls.map(([name]) => name);

        expect($.fn.jquery).toEqual('1.11.3');
        expect(names.filter(name => name.startsWith('on'))).toEqual([]);
    });

    it('does not leave onfocusin on window', () => {
        expect('onfocusin' in window).toEqual(false);
    });

    it('handles delegated focusin and focusout events', () => {
        const events = [];
        const container = $('<div><input><input></div>').appendTo('body');
        const inputs = container.find('input');

        container.on('focusin focusout', 'input', e => events.push(`${e.type} ${inputs.index(e.target)}`));
        inputs[0].focus();
        inputs[1].focus();
        container.remove();

        expect(events.slice(0, 3)).toEqual(['focusin 0', 'focusout 0', 'focusin 1']);
    });
});
