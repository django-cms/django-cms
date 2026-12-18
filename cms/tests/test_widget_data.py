"""Form input encoded the way each field's widget reads it.

Two layers, tested separately on purpose:

* ``cms.forms._widget_data`` on its own, against widgets declared here. The
  interesting widgets are other people's -- a MultiWidget from
  djangocms-frontend, an attributes widget, a bespoke indexed one in a
  project's own package -- so the tests declare the *shapes* rather than depending on any of
  them being installed.
* :meth:`~cms.core.plugin_base.CMSPluginBase.clean_plugin_data`, which is where
  a caller with no browser meets a form that expects one.
"""

from unittest.mock import patch

from django import forms
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.test import SimpleTestCase
from django.utils.datastructures import MultiValueDict

from cms.api import add_plugin, create_page
from cms.forms._widget_data import (
    as_widget_data,
    posted_values,
    refuse_unreadable,
    unreadable,
)
from cms.test_utils.project.pluginapp.plugins.link.cms_plugins import LinkPlugin
from cms.test_utils.project.pluginapp.plugins.link.models import Link
from cms.test_utils.testcases import CMSTestCase


# ---------------------------------------------------------------------------
# widgets standing in for the shapes that exist in the wild
# ---------------------------------------------------------------------------
class PairWidget(forms.MultiWidget):
    """A MultiWidget, the shape djangocms-frontend's spacing and title fields use."""

    def __init__(self, **kwargs):
        kwargs.setdefault("widgets", (forms.TextInput(), forms.TextInput()))
        super().__init__(**kwargs)

    def decompress(self, value):
        if isinstance(value, dict):
            return [value.get("left", ""), value.get("right", "")]
        return ["", ""]


class PairField(forms.MultiValueField):
    def __init__(self, **kwargs):
        kwargs.setdefault(
            "fields", (forms.CharField(required=False), forms.CharField(required=False))
        )
        kwargs.setdefault("require_all_fields", False)
        kwargs.setdefault("widget", PairWidget())
        super().__init__(**kwargs)

    def compress(self, data_list):
        if not data_list:
            return {}
        return {"left": data_list[0], "right": data_list[1]}


class NestedWidget(forms.MultiWidget):
    """Sub-widgets with names of their own, one composite and one multi-valued."""

    def __init__(self, **kwargs):
        kwargs.setdefault(
            "widgets",
            {"pair": PairWidget(), "tags": forms.SelectMultiple(choices=[("a", "A"), ("b", "B")])},
        )
        super().__init__(**kwargs)

    def decompress(self, value):
        if isinstance(value, dict):
            return [value.get("pair"), value.get("tags")]
        return [None, None]


class IndexedWidget(forms.Widget):
    """Reads ``<name>__<i>`` keys and nothing else, with no inverse declared.

    The shape of a bespoke widget in a project's own package: it never looks at
    ``data[name]``, so the obvious value is invisible to it.
    """

    def value_from_datadict(self, data, files, name):
        prefix = f"{name}__"
        return [data[key] for key in sorted(data) if key.startswith(prefix)]


class DeclaredIndexedWidget(IndexedWidget):
    """The same protocol, with the inverse declared beside the decoder."""

    def value_to_datadict(self, name, value):
        return {f"{name}__{index}": item for index, item in enumerate(value or ())}


class ExplodingWidget(forms.Widget):
    def value_from_datadict(self, data, files, name):
        raise RuntimeError("this widget cannot read anything")


class PostedValuesTest(SimpleTestCase):
    """What a browser would have posted under one field's own key."""

    def test_none_is_nothing_posted_rather_than_the_value_none(self):
        field = forms.MultipleChoiceField(choices=[("a", "A")])
        self.assertEqual(posted_values(field, None), [])

    def test_empty_string_is_nothing_for_a_field_taking_several_values(self):
        field = forms.MultipleChoiceField(choices=[("a", "A")])
        self.assertEqual(posted_values(field, ""), [])

    def test_empty_string_is_a_real_submission_for_a_scalar_field(self):
        self.assertEqual(posted_values(forms.CharField(), ""), [""])

    def test_a_list_is_spread_for_a_field_taking_several_values(self):
        field = forms.MultipleChoiceField(choices=[("a", "A"), ("b", "B")])
        self.assertEqual(posted_values(field, ["a", "b"]), ["a", "b"])

    def test_a_list_is_spread_for_a_multiple_hidden_input(self):
        # It reads getlist() but does not set allow_multiple_selected.
        field = forms.MultipleChoiceField(
            choices=[("a", "A"), ("b", "B")], widget=forms.MultipleHiddenInput()
        )
        self.assertEqual(posted_values(field, ["a", "b"]), ["a", "b"])
        self.assertEqual(posted_values(field, ""), [])

    def test_a_list_is_one_value_for_a_scalar_field(self):
        # A JSONField holding an array. Spreading it would hand the field the
        # array's last element instead of the array.
        self.assertEqual(posted_values(forms.JSONField(), [1, 2]), [[1, 2]])

    def test_an_empty_list_is_nothing_posted_for_a_scalar_field(self):
        # MultiValueDict.get returns its default for a stored [], so [[]] would
        # satisfy getlist and read back as None through get.
        self.assertEqual(posted_values(forms.CharField(), []), [])

    def test_an_empty_container_is_posted_as_json_for_a_json_field(self):
        # The one field for which [] and {} are values. Django's JSONField
        # cleans the Python containers to None, and reads the strings back.
        self.assertEqual(posted_values(forms.JSONField(), []), ["[]"])
        self.assertEqual(posted_values(forms.JSONField(), ()), ["[]"])
        self.assertEqual(posted_values(forms.JSONField(), {}), ["{}"])

    def test_a_field_this_encoder_has_never_seen_still_posts_its_value(self):
        self.assertEqual(posted_values(None, "x"), ["x"])


class AsWidgetDataTest(SimpleTestCase):
    def test_the_callers_own_key_is_always_kept(self):
        fields = {"name": forms.CharField()}
        encoded = as_widget_data(fields, {"name": "Lizzie"})
        self.assertEqual(encoded.get("name"), "Lizzie")

    def test_a_multiwidget_gets_the_indexed_keys_it_reads(self):
        fields = {"pair": PairField()}
        value = {"left": "L", "right": "R"}
        encoded = as_widget_data(fields, {"pair": value})

        self.assertEqual(encoded.get("pair_0"), "L")
        self.assertEqual(encoded.get("pair_1"), "R")
        self.assertEqual(
            fields["pair"].widget.value_from_datadict(encoded, {}, "pair"), ["L", "R"]
        )

    def test_a_multiwidget_names_its_sub_widgets_and_each_reads_its_own_keys(self):
        # A widget built from a dict names its sub-widgets itself, and a
        # sub-widget may be composite or take several values. `nested_0` and
        # `nested_1` would be read by nothing here.
        widget = NestedWidget()
        fields = {"nested": forms.Field(widget=widget)}
        value = {"pair": {"left": "L", "right": "R"}, "tags": ["a", "b"]}
        encoded = as_widget_data(fields, {"nested": value})

        self.assertEqual(encoded.get("nested_pair_0"), "L")
        self.assertEqual(encoded.get("nested_pair_1"), "R")
        self.assertEqual(encoded.getlist("nested_tags"), ["a", "b"])
        self.assertNotIn("nested_0", encoded)
        self.assertEqual(
            widget.value_from_datadict(encoded, {}, "nested"), [["L", "R"], ["a", "b"]]
        )
        self.assertEqual(unreadable(fields, {"nested": value}, encoded), {})

    def test_a_list_is_a_multiwidgets_parts_already(self):
        # As MultiWidget itself renders one: only a value that is not a list
        # goes through decompress.
        fields = {"pair": PairField()}
        encoded = as_widget_data(fields, {"pair": ["L", "R"]})

        self.assertEqual(encoded.get("pair_0"), "L")
        self.assertEqual(encoded.get("pair_1"), "R")

    def test_a_declared_inverse_is_used_where_one_exists(self):
        fields = {"rows": forms.JSONField(widget=DeclaredIndexedWidget())}
        encoded = as_widget_data(fields, {"rows": ["a", "b"]})

        self.assertEqual(encoded.get("rows__0"), "a")
        self.assertEqual(encoded.get("rows__1"), "b")

    def test_a_declared_inverse_is_preferred_over_the_multiwidget_rule(self):
        class DeclaringPairWidget(PairWidget):
            def value_to_datadict(self, name, value):
                return {f"{name}_0": "declared", f"{name}_1": "declared"}

        fields = {"pair": PairField(widget=DeclaringPairWidget())}
        encoded = as_widget_data(fields, {"pair": {"left": "L", "right": "R"}})

        self.assertEqual(encoded.get("pair_0"), "declared")

    def test_an_encoder_that_raises_part_way_leaves_none_of_its_keys(self):
        # The first sub-widget's key is written before the second one's
        # encoder raises. Left in place, the widget would read half the value
        # and unreadable() would take that for the value having arrived.
        class RaisingInput(forms.TextInput):
            def value_to_datadict(self, name, value):
                raise RuntimeError("this widget cannot encode anything")

        fields = {"pair": PairField(widget=PairWidget(widgets=(forms.TextInput(), RaisingInput())))}
        values = {"pair": {"left": "L", "right": "R"}}
        encoded = as_widget_data(fields, values)

        self.assertNotIn("pair_0", encoded)
        self.assertNotIn("pair_1", encoded)
        self.assertEqual(
            unreadable(fields, values, encoded), {"pair": ("PairWidget", "ignored")}
        )

    def test_a_field_absent_from_the_values_is_not_invented(self):
        encoded = as_widget_data({"pair": PairField()}, {})
        self.assertNotIn("pair_0", encoded)


class UnreadableTest(SimpleTestCase):
    def test_a_widget_that_ignores_the_encoding_is_reported(self):
        fields = {"rows": forms.JSONField(widget=IndexedWidget())}
        values = {"rows": ["a", "b"]}

        findings = unreadable(fields, values, as_widget_data(fields, values))

        self.assertEqual(findings, {"rows": ("IndexedWidget", "ignored")})

    def test_declaring_the_inverse_clears_the_report(self):
        fields = {"rows": forms.JSONField(widget=DeclaredIndexedWidget())}
        values = {"rows": ["a", "b"]}

        self.assertEqual(unreadable(fields, values, as_widget_data(fields, values)), {})

    def test_an_unchecked_checkbox_is_not_reported(self):
        # False and "nothing posted" are the same submission for a checkbox, so
        # the widget answering False is the right answer, not a lost value.
        fields = {"flag": forms.BooleanField(required=False)}
        values = {"flag": False}

        self.assertEqual(unreadable(fields, values, as_widget_data(fields, values)), {})

    def test_a_checked_checkbox_is_not_reported(self):
        fields = {"flag": forms.BooleanField(required=False)}
        values = {"flag": True}

        self.assertEqual(unreadable(fields, values, as_widget_data(fields, values)), {})

    def test_a_multiwidget_whose_parts_are_all_empty_is_not_reported(self):
        # The regression this comparison replaced a heuristic for: the widget
        # read {"left": "", "right": ""} perfectly, into ["", ""]. Judging the
        # decoded value for emptiness called that a lost value and refused a
        # write that was entirely correct.
        fields = {"pair": PairField()}
        values = {"pair": {"left": "", "right": ""}}

        self.assertEqual(unreadable(fields, values, as_widget_data(fields, values)), {})

    def test_a_widget_that_raises_is_reported_as_an_error(self):
        fields = {"boom": forms.CharField(widget=ExplodingWidget())}
        values = {"boom": "x"}

        self.assertEqual(
            unreadable(fields, values, as_widget_data(fields, values)),
            {"boom": ("ExplodingWidget", "error")},
        )

    def test_nothing_posted_has_nothing_to_report(self):
        fields = {"rows": forms.JSONField(widget=IndexedWidget())}
        for value in (None, []):
            with self.subTest(value=value):
                values = {"rows": value}
                self.assertEqual(
                    unreadable(fields, values, as_widget_data(fields, values)), {}
                )

    def test_a_declared_inverse_that_encodes_nothing_is_reported(self):
        # The hook's contract: what it encodes, the widget's own
        # value_from_datadict() reads back. A declaration that does not is
        # refused like no declaration at all, rather than believed.
        class LyingWidget(IndexedWidget):
            def value_to_datadict(self, name, value):
                return {}

        fields = {"rows": forms.JSONField(widget=LyingWidget())}
        values = {"rows": ["a"]}

        self.assertEqual(
            unreadable(fields, values, as_widget_data(fields, values)),
            {"rows": ("LyingWidget", "ignored")},
        )


class RefuseUnreadableTest(SimpleTestCase):
    def setUp(self):
        self.fields = {"rows": forms.JSONField(widget=IndexedWidget())}

    def _encoded(self, values):
        return as_widget_data(self.fields, values)

    def test_a_supplied_value_is_refused_as_the_callers_own(self):
        supplied = {"rows": ["a"]}

        with self.assertRaises(ValidationError) as caught:
            refuse_unreadable(self.fields, supplied, {}, self._encoded(supplied))

        message = caught.exception.message_dict["rows"][0]
        self.assertIn("A value was supplied", message)
        self.assertIn("IndexedWidget", message)

    def test_a_stored_value_is_refused_as_data_a_partial_change_would_lose(self):
        stored = {"rows": ["a"]}

        with self.assertRaises(ValidationError) as caught:
            refuse_unreadable(self.fields, {}, stored, self._encoded(stored))

        message = caught.exception.message_dict["rows"][0]
        self.assertIn("already holds a value", message)

    def test_a_stored_value_the_caller_is_replacing_is_not_refused_twice(self):
        # The caller sent this field, so its stored value is going away either
        # way: only the supplied sentence applies.
        supplied = stored = {"rows": ["a"]}

        with self.assertRaises(ValidationError) as caught:
            refuse_unreadable(self.fields, supplied, stored, self._encoded(stored))

        self.assertEqual(len(caught.exception.message_dict["rows"]), 1)

    def test_an_empty_stored_value_has_nothing_to_lose(self):
        refuse_unreadable(self.fields, {}, {"rows": None}, self._encoded({"rows": None}))

    def test_nothing_unreadable_raises_nothing(self):
        fields = {"name": forms.CharField()}
        values = {"name": "Lizzie"}
        refuse_unreadable(fields, values, {}, as_widget_data(fields, values))


class CleanPluginDataTest(CMSTestCase):
    """The step between a caller's ``data`` and the plugin's bound form."""

    def setUp(self):
        page = create_page("home", "nav_playground.html", "en")
        self.placeholder = page.get_placeholders("en").get(slot="body")
        self.link = add_plugin(
            self.placeholder,
            "LinkPlugin",
            "en",
            name="Original",
            external_link="https://example.com/original",
        )

    def _clean(self, data, instance=None):
        return LinkPlugin.clean_plugin_data(self.placeholder.source, data, instance=instance)

    # -- widget-shaped input -------------------------------------------------
    def test_a_composite_widgets_value_reaches_its_field(self):
        class PairForm(forms.ModelForm):
            name = PairField()

            class Meta:
                model = Link
                fields = ["name", "external_link"]

            def clean_name(self):
                pair = self.cleaned_data["name"]
                return f"{pair['left']}/{pair['right']}"

        with patch.object(LinkPlugin, "form", PairForm):
            form = self._clean(
                {
                    "name": {"left": "L", "right": "R"},
                    "external_link": "https://example.com/",
                }
            )

        self.assertEqual(form.cleaned_data["name"], "L/R")

    def test_a_change_to_another_field_keeps_a_stored_file(self):
        """A file left out of a change is kept, not refused as unreadable.

        A file widget reads uploads, never ``data``, so the stored file cannot
        be handed back to it. It does not need to be: ``FileField.clean()``
        answers with the initial file when nothing is uploaded.
        """
        stored = ContentFile(b"stored", name="stored.txt")

        class FileForm(forms.ModelForm):
            attachment = forms.FileField(required=False)

            class Meta:
                model = Link
                fields = ["name", "external_link"]

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.initial["attachment"] = stored

        with patch.object(LinkPlugin, "form", FileForm):
            form = self._clean({"name": "Renamed"}, instance=self.link)

        self.assertEqual(form.cleaned_data["name"], "Renamed")
        self.assertIs(form.cleaned_data["attachment"], stored)

    def test_a_value_supplied_for_a_disabled_field_is_refused(self):
        """A disabled field cleans to its initial value whatever is sent.

        The widget reads the supplied value perfectly well; the form then
        ignores it. The write would report success having changed nothing.
        """

        class DisabledForm(forms.ModelForm):
            name = forms.CharField(disabled=True)

            class Meta:
                model = Link
                fields = ["name", "external_link"]

        with patch.object(LinkPlugin, "form", DisabledForm):
            with self.assertRaises(ValidationError) as caught:
                self._clean({"name": "Renamed"}, instance=self.link)
            self.assertIn("disabled", caught.exception.message_dict["name"][0])

            # Any value, the one it already holds included: nothing here can
            # tell a caller's raw value from the form's own reliably.
            with self.assertRaises(ValidationError):
                self._clean({"name": "Original"}, instance=self.link)

            # Leaving it out is how a disabled field is left alone.
            form = self._clean({"external_link": "https://example.com/new"}, instance=self.link)
            self.assertEqual(form.cleaned_data["name"], "Original")

    def test_a_disabled_field_its_widget_cannot_read_back_does_not_block_a_change(self):
        """The form keeps a disabled field's initial value, so nothing is lost.

        Refusing would leave no way to change the plugin at all, since a value
        sent for a disabled field is refused as well.
        """

        class DisabledRowsForm(forms.ModelForm):
            rows = forms.Field(disabled=True, required=False, widget=IndexedWidget())

            class Meta:
                model = Link
                fields = ["name", "external_link"]

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.initial["rows"] = ["a"]

        with patch.object(LinkPlugin, "form", DisabledRowsForm):
            form = self._clean({"name": "Renamed"}, instance=self.link)

        self.assertEqual(form.cleaned_data["name"], "Renamed")
        self.assertEqual(form.cleaned_data["rows"], ["a"])

    def test_a_multiple_hidden_input_takes_and_keeps_several_values(self):
        class HiddenTagsForm(forms.ModelForm):
            tags = forms.MultipleChoiceField(
                choices=[("a", "A"), ("b", "B")], widget=forms.MultipleHiddenInput()
            )

            class Meta:
                model = Link
                fields = ["name", "external_link"]

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.initial["tags"] = ["a", "b"]

        with patch.object(LinkPlugin, "form", HiddenTagsForm):
            form = self._clean({"name": "Renamed"}, instance=self.link)
            self.assertEqual(form.cleaned_data["tags"], ["a", "b"])

            form = self._clean({"tags": ["b"]}, instance=self.link)
            self.assertEqual(form.cleaned_data["tags"], ["b"])

    def test_a_nullable_boolean_takes_true_false_and_none(self):
        """``False`` is a value here, not an absence, and is read as one.

        ``NullBooleanSelect`` decodes the Python booleans as well as the
        strings its options post, so nothing needs encoding for it.
        """

        def form_with(stored):
            class FlagForm(forms.ModelForm):
                flag = forms.NullBooleanField(required=False)

                class Meta:
                    model = Link
                    fields = ["name", "external_link"]

                def __init__(self, *args, **kwargs):
                    super().__init__(*args, **kwargs)
                    self.initial["flag"] = stored

            return FlagForm

        for value in (True, False, None):
            with self.subTest(supplied=value), patch.object(LinkPlugin, "form", form_with(True)):
                form = self._clean({"flag": value}, instance=self.link)
                self.assertIs(form.cleaned_data["flag"], value)
            with self.subTest(stored=value), patch.object(LinkPlugin, "form", form_with(value)):
                form = self._clean({"name": "Renamed"}, instance=self.link)
                self.assertIs(form.cleaned_data["flag"], value)

    def test_a_change_to_another_field_keeps_a_composite_value(self):
        """The baseline is the stored value, not the widget's rendering of it.

        ``BoundField.value()`` answers with the value itself;
        ``format_value()`` belongs to rendering and is never asked. So a
        widget whose rendered output it could not take apart again loses
        nothing.
        """
        stored = {"left": "L", "right": "R"}

        class RenderOnlyWidget(PairWidget):
            def format_value(self, value):
                return "not something decompress() could take apart"

        class StoredPairForm(forms.ModelForm):
            pair = PairField(widget=RenderOnlyWidget())

            class Meta:
                model = Link
                fields = ["name", "external_link"]

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.initial["pair"] = stored

        with patch.object(LinkPlugin, "form", StoredPairForm):
            form = self._clean({"name": "Renamed"}, instance=self.link)

        self.assertEqual(form.cleaned_data["name"], "Renamed")
        self.assertEqual(form.cleaned_data["pair"], stored)

    def test_an_empty_json_container_is_kept_as_one(self):
        """``[]`` and ``{}`` are values of a JSON field, not the absence of one.

        For an optional field, as in a browser: a required ``JSONField``
        refuses an empty container there too, which is Django's own rule.
        """

        def form_with(stored):
            class JSONForm(forms.ModelForm):
                payload = forms.JSONField(required=False)

                class Meta:
                    model = Link
                    fields = ["name", "external_link"]

                def __init__(self, *args, **kwargs):
                    super().__init__(*args, **kwargs)
                    self.initial["payload"] = stored

            return JSONForm

        for empty in ([], {}):
            with self.subTest(stored=empty), patch.object(LinkPlugin, "form", form_with(empty)):
                form = self._clean({"name": "Renamed"}, instance=self.link)
                self.assertEqual(form.cleaned_data["payload"], empty)
            with self.subTest(supplied=empty), patch.object(LinkPlugin, "form", form_with([1])):
                form = self._clean({"payload": empty}, instance=self.link)
                self.assertEqual(form.cleaned_data["payload"], empty)

    def test_a_value_no_widget_reads_is_refused_rather_than_dropped(self):
        class IgnoringForm(forms.ModelForm):
            name = forms.CharField(widget=IndexedWidget())

            class Meta:
                model = Link
                fields = ["name", "external_link"]

        with patch.object(LinkPlugin, "form", IgnoringForm):
            with self.assertRaises(ValidationError) as caught:
                self._clean(
                    {"name": "Lizzie", "external_link": "https://example.com/"}
                )

        self.assertIn("IndexedWidget", caught.exception.message_dict["name"][0])
