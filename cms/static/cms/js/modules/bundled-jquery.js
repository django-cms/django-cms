/*
 * Copyright (c) 2013, django CMS Association
 * Licensed under BSD
 * https://github.com/django-cms/django-cms
 *
 * Loads the bundled jQuery without violating a Content-Security-Policy.
 *
 * If `onfocusin` is not in window, jQuery 1.11.3 sets an inline `onfocusin` attribute to find out whether
 * the event bubbles. A policy without 'unsafe-inline' reports that. Current browsers support `focusin` but
 * do not have the property, so it is defined only while jQuery loads.
 *
 * This is a CommonJS module because jsTree and jQuery UI need `require('jquery')` to return jQuery itself.
 */

const isMissing = !('onfocusin' in window);

if (isMissing) {
    window.onfocusin = null;
}

module.exports = require('../libs/jquery.min.js');

if (isMissing) {
    delete window.onfocusin;
}
