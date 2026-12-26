"""Tests for the permission signal receivers in ``cms.signals.permissions``."""
from unittest.mock import patch

from django.db import DEFAULT_DB_ALIAS

from cms.api import create_page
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
