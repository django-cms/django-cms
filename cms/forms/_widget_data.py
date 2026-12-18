"""Form input in the shape each field's widget reads it.

Private to the CMS: the helpers behind :meth:`CMSPluginBase.clean_plugin_data
<cms.core.plugin_base.CMSPluginBase.clean_plugin_data>`, with no API of their
own to rely on. The one public piece is the widget hook below.

``Form(data=...)`` expects the flat mapping an HTML POST produces, and every
widget turns it back into a Python value through ``value_from_datadict``. Django
has no inverse, because a browser never needs one. A caller with no browser
does: a composite widget does not read ``data[name]`` but the keys its own
template emits, so a value left under the field's name is read as empty while
the form still reports ``is_valid()``.

So the keys the widget reads are written beside the caller's own value. Two
rules decide how, in order:

1. ``widget.value_to_datadict(name, value)``, if the widget defines it. This is
   the **hook**: a widget whose input is of its own invention declares the
   inverse next to the ``value_from_datadict`` that decodes it. It returns a
   mapping of the keys the widget reads to their values, or to a list of values
   for a key read with ``getlist``.
2. ``MultiWidget.decompress(value)``, the inverse of what ``MultiWidget``
   reassembles, one key per sub-widget.

The result is a :class:`~django.utils.datastructures.MultiValueDict`, not a
:class:`~django.http.QueryDict`: a QueryDict coerces every value to a string,
which would hand a ``JSONField`` the ``repr`` of a dict.

What no widget reads is **refused, not dropped**: see :func:`unreadable`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping

from django.forms.fields import FileField, JSONField
from django.forms.widgets import MultipleHiddenInput, MultiWidget
from django.utils.datastructures import MultiValueDict


def _encode_declared(widget, name, value, out):
    """What the widget's own ``value_to_datadict`` says its input looks like.

    Anything but a mapping is a broken declaration and is left for
    :func:`unreadable` to report, rather than written half-way.
    """
    encoded = widget.value_to_datadict(name, value)
    if not isinstance(encoded, Mapping):
        return False
    for key, part in encoded.items():
        out.setlist(key, list(part) if isinstance(part, (list, tuple)) else [part])
    return True


def _encode_multiwidget(widget, name, value, out):
    """One key per sub-widget, named and taken apart as the widget does it.

    As ``MultiWidget`` renders: a list is the parts already, anything else goes
    through ``decompress``, and each part belongs to the sub-widget named
    ``name + widgets_names[i]``. A part is encoded for the sub-widget that reads
    it, so a child that is itself composite gets its own keys.
    """
    parts = value if isinstance(value, (list, tuple)) else widget.decompress(value)
    for suffix, subwidget, part in zip(widget.widgets_names, widget.widgets, parts, strict=False):
        key = name + suffix
        encoder = encoder_for(subwidget)
        if encoder is None or not encoder(subwidget, key, part, out):
            out.setlist(key, _posted(subwidget, part))
    return True


def encoder_for(widget):
    """The encoder for *widget*, or ``None`` if it reads plain data already.

    A declared inverse is believed over the rule inferred from the widget's
    class, so a ``MultiWidget`` that reads its input some other way can say so.
    """
    if widget is None:
        return None
    if callable(getattr(widget, "value_to_datadict", None)):
        return _encode_declared
    if isinstance(widget, MultiWidget):
        return _encode_multiwidget
    return None


def posted_values(field, value):
    """*value* as the list of values posted under its own key.

    Three distinctions a browser makes for free and a Python caller does not:

    * ``None`` is **nothing posted**, not the value ``None``, which a widget
      reading ``getlist`` would clean as a choice called "None".
    * ``""`` is nothing for a field that takes several values: an empty
      multi-select posts no key at all. For any other field it is a real empty
      submission.
    * A **list** is several posted values for a field that takes several, and
      one value that happens to be a list for a field that does not, such as a
      ``JSONField`` holding an array.

    The signal is the widget's ``allow_multiple_selected``, because the widget
    is what reads the data. ``MultipleHiddenInput`` takes several values without
    setting it, and is recognised by its class.

    An empty list is nothing posted for a scalar field too:
    :meth:`MultiValueDict.get <django.utils.datastructures.MultiValueDict.get>`
    returns its default for a stored ``[]``, so ``[[]]`` would read back as
    ``None``.

    A ``JSONField`` is the exception, since an empty container is a value
    there, and the field would clean a Python ``[]`` or ``{}`` to ``None``. It
    is posted as the JSON a browser would send, ``"[]"`` or ``"{}"``.
    """
    if isinstance(field, JSONField) and isinstance(value, (list, tuple, dict)) and not value:
        return [json.dumps(value)]
    return _posted(getattr(field, "widget", None), value)


def _posted(widget, value):
    """:func:`posted_values`, asked of the widget that reads the value."""
    if value is None:
        return []
    several = isinstance(widget, MultipleHiddenInput) or bool(
        getattr(widget, "allow_multiple_selected", False))
    if isinstance(value, (list, tuple)):
        if several:
            return list(value)
        return [value] if value else []
    if value == "" and several:
        return []
    return [value]


def as_widget_data(fields, values):
    """*values*, plus the keys their composite widgets read.

    ``fields`` is ``form.fields`` of an instantiated form rather than
    ``base_fields``, so that a field a form adds in its ``__init__`` is encoded
    too.

    A key in *values* that is not a field's name is taken as a widget's own key
    and wins over what an encoder writes there, so a caller can still change
    one part of a composite value. A value whose encoder raises is left
    unencoded for :func:`unreadable` to report: whatever keys the encoder had
    written by then are discarded, so that half a value is never read as one.
    """
    out = MultiValueDict()
    for name, field in fields.items():
        if name not in values:
            continue
        widget = getattr(field, "widget", None)
        encoder = encoder_for(widget)
        if encoder is None:
            continue
        # Into a mapping of its own first: an encoder that raises part-way has
        # already written some of its keys.
        keys = MultiValueDict()
        try:
            encoder(widget, name, values[name], keys)
        except Exception:
            continue
        for key, posted in keys.lists():
            out.setlist(key, posted)

    # The caller's own entries go in last: the plain value beside its encoding
    # for a field's name, and for any other key a widget's key addressed
    # directly (``name_1`` of a MultiWidget), which an encoding of the whole
    # value must not overwrite.
    for name, value in values.items():
        out.setlist(name, posted_values(fields.get(name), value))
    return out


def unreadable(fields, values, encoded):
    """Which of *values* did not reach their field, and why.

    Returns ``{field name: (widget class name, reason)}``, where *reason* is
    ``"ignored"`` when the widget took no notice of the encoding and
    ``"error"`` when asking it raised. Empty when everything landed.

    Each widget is asked what it reads from the encoded data and what it reads
    from a submission that said nothing at all. A value is reported when the
    two agree *and* the caller did not supply that same answer: an unchecked
    checkbox and an absent one are the same submission, so ``False`` has been
    read correctly by a widget that answers ``False`` either way. No judgement
    is made about what counts as an empty value.

    A value that encodes to no submission at all (:func:`posted_values`
    returning ``[]``) is skipped, there being nothing for a widget to ignore.
    """
    silent = MultiValueDict()
    findings = {}
    for name, field in fields.items():
        if name not in values or not posted_values(field, values[name]):
            continue
        widget = getattr(field, "widget", None)
        if widget is None:
            continue
        try:
            decoded = widget.value_from_datadict(encoded, {}, name)
            unposted = widget.value_from_datadict(silent, {}, name)
        except Exception:
            findings[name] = (type(widget).__name__, "error")
            continue
        if decoded == unposted and values[name] != unposted:
            findings[name] = (type(widget).__name__, "ignored")
    return findings


def refuse_unreadable(fields, supplied, stored, encoded):
    """Refuse a plugin write whose values would not reach their fields.

    Three findings, reported together and keyed by field name like any other
    form error:

    * a value the **caller supplied** that its widget does not read. The write
      would succeed having lost it.
    * a value **already stored** that cannot be re-encoded. The caller did not
      send this field, so a partial change would re-save the plugin with it
      emptied. A stored file is exempt: the form keeps it when none is
      uploaded. So is a disabled field, which the form cleans from its initial
      value.
    * a value supplied for a **disabled** field, which the form never reads.

    :raises ~django.core.exceptions.ValidationError: keyed by field name.
    """
    from django.core.exceptions import ValidationError
    from django.utils.translation import gettext as _

    errors = {}
    for name, (widget, reason) in unreadable(fields, supplied, encoded).items():
        if reason == "error":
            errors[name] = [
                _("%(widget)s could not read this value. It is refused rather "
                  "than written as empty.") % {"widget": widget}]
        else:
            errors[name] = [
                _("A value was supplied but %(widget)s does not read it, so it "
                  "would be stored empty. Encode it as that widget's own input, "
                  "or give the widget a value_to_datadict() inverse. The value "
                  "is refused rather than lost.") % {"widget": widget}]

    # A form cleans a disabled field from its initial value and never looks at
    # what was sent. Any value is refused, an unchanged one included: telling
    # the two apart would mean comparing a caller's raw value with a form's,
    # which differ in type.
    for name in supplied:
        if getattr(fields.get(name), "disabled", False):
            errors.setdefault(name, []).append(
                _("This field is disabled, so the form ignores any value sent "
                  "for it. Leave it out. The value is refused rather than "
                  "silently dropped."))

    # A file widget reads uploads, never `data`, so a stored file cannot be
    # read back -- and FileField.clean() answers with the initial file anyway.
    # A disabled field keeps its initial value too, whatever its widget reads.
    outstanding = {name: value for name, value in stored.items()
                   if name not in supplied
                   and not isinstance(fields.get(name), FileField)
                   and not getattr(fields.get(name), "disabled", False)}
    for name, (widget, _reason) in unreadable(fields, outstanding, encoded).items():
        errors.setdefault(name, []).append(
            _("This field already holds a value that %(widget)s cannot read "
              "back, so changing another field would silently empty it. Send "
              "this field explicitly, or give the widget a "
              "value_to_datadict() inverse.") % {"widget": widget})

    if errors:
        raise ValidationError(errors)
