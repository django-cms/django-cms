"""Tests for the permission signal receivers in ``cms.signals.permissions``."""
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.db import DEFAULT_DB_ALIAS
from django.test.utils import override_settings

from cms.api import create_page
from cms.cache import _get_cache_version
from cms.cache.page import set_page_cache
from cms.models import PagePermission
from cms.signals import permissions as permission_signals
from cms.test_utils.testcases import CMSTestCase, TransactionCMSTestCase


class ViewRestrictionPageCacheMixin:
    def setUp(self):
        super().setUp()
        self.user = self._create_user("restricted-user", is_staff=True)
        self.page = create_page("restricted", "nav_playground.html", "en")

    def _restriction_exists(self):
        return PagePermission.objects.filter(page=self.page, user=self.user, can_view=True).exists()

    def _restrict(self):
        return PagePermission.objects.create(page=self.page, user=self.user, can_view=True)


class ViewRestrictionPageCacheTests(ViewRestrictionPageCacheMixin, CMSTestCase):
    """Saving a view restriction within a transaction."""

    def test_invalidates_again_on_commit_of_the_saving_database(self):
        with patch.object(permission_signals, "invalidate_cms_page_cache") as invalidate:
            with patch.object(permission_signals.transaction, "on_commit") as on_commit:
                self._restrict()
        invalidate.assert_called_once_with()
        on_commit.assert_called_once_with(invalidate, using=DEFAULT_DB_ALIAS)

    def test_commit_invalidates_page_cache(self):
        with patch.object(permission_signals, "invalidate_cms_page_cache") as invalidate:
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                self._restrict()
                self.assertEqual(invalidate.call_count, 1)
        self.assertEqual(len(callbacks), 1)
        self.assertEqual(invalidate.call_count, 2)

    def test_permission_without_view_restriction_keeps_page_cache(self):
        with patch.object(permission_signals, "invalidate_cms_page_cache") as invalidate:
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                PagePermission.objects.create(page=self.page, user=self.user, can_change=True)
        self.assertEqual(callbacks, [])
        self.assertFalse(invalidate.called)


@override_settings(
    CMS_PAGE_CACHE=True,
    # Leave the CMS page cache as the only cache in front of the page.
    MIDDLEWARE=[m for m in settings.MIDDLEWARE if "django.middleware.cache" not in m],
)
class ViewRestrictionInFlightRequestTests(ViewRestrictionPageCacheMixin, CMSTestCase):
    """A view restriction saved while an anonymous request is being answered."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.url = self.page.get_absolute_url("en")

    def _get_while_restricting(self):
        """Requests the page; the restriction is saved after the request passed
        the view permission check, just before its response is cached."""
        def restrict_then_cache(response):
            self._restrict()
            return set_page_cache(response)

        with patch("cms.page_rendering.set_page_cache", side_effect=restrict_then_cache) as callback:
            response = self.client.get(self.url)
        self.assertEqual(callback.call_count, 1)
        return response

    def test_in_flight_response_is_not_served_from_page_cache(self):
        # The request was authorized while the page was public ...
        self.assertEqual(self._get_while_restricting().status_code, 200)
        self.assertTrue(self._restriction_exists())

        # ... but its response must not be what the next visitors get.
        self.assertNotEqual(self.client.get(self.url).status_code, 200)

    def test_in_flight_response_keeps_page_cache_invalidated(self):
        version = _get_cache_version()

        self._get_while_restricting()

        # Caching the response must not write back the version it started with
        self.assertGreater(_get_cache_version(), version)

    def test_response_is_cached_without_invalidation(self):
        self.assertEqual(self.client.get(self.url).status_code, 200)
        version = _get_cache_version()
        with patch("cms.views.get_page_from_request") as get_page:
            # Answered by the page cache: the page is not even looked up
            self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertFalse(get_page.called)
        self.assertEqual(_get_cache_version(), version)


class ViewRestrictionPageCacheAutocommitTests(ViewRestrictionPageCacheMixin, TransactionCMSTestCase):
    """Saving a view restriction without a transaction."""

    def test_invalidates_page_cache_after_restriction_is_written(self):
        # ``on_commit`` calls back at once in autocommit mode. Invalidating
        # before the row exists would let an anonymous request cache the
        # still public page again, with nothing to invalidate it afterwards.
        written = []

        def record():
            written.append(self._restriction_exists())

        with patch.object(permission_signals, "invalidate_cms_page_cache", side_effect=record):
            self._restrict()

        self.assertTrue(written)
        self.assertTrue(written[-1], "The page cache was last invalidated before the restriction was saved")
