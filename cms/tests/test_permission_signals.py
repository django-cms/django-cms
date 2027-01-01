"""Tests for the permission signal receivers and their handling of ``raw`` events.

``loaddata`` saves objects with ``raw=True`` and, as of Django 6.1, also forwards
``raw=True`` to ``m2m_changed``. While a fixture is being loaded the related rows
are not guaranteed to exist yet, so the receivers must not hit the database or
invalidate any cache.
"""
import contextlib
import os
import tempfile
import unittest
from io import StringIO
from unittest.mock import patch

import django
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, update_last_login
from django.core.cache import cache
from django.core.management import call_command
from django.db import DEFAULT_DB_ALIAS, connection
from django.test.utils import CaptureQueriesContext, override_settings

from cms.api import create_page
from cms.cache import _get_cache_version
from cms.cache.page import set_page_cache
from cms.models import GlobalPagePermission, PagePermission, PageUser, PageUserGroup
from cms.signals import permissions as permission_signals
from cms.test_utils.testcases import CMSTestCase, TransactionCMSTestCase
from cms.utils.permissions import current_user

User = get_user_model()

#: Only Django 6.1+ tells receivers that an ``m2m_changed`` event belongs to a fixture.
M2M_CHANGED_SENDS_RAW = django.VERSION >= (6, 1)


@contextlib.contextmanager
def patched_permission_caches():
    """Replace everything the receivers use to invalidate caches."""
    with patch.object(permission_signals, "menu_pool") as menu_pool:
        with patch.object(permission_signals, "clear_user_permission_cache") as clear_cache:
            yield menu_pool, clear_cache


class PermissionCacheAssertionsMixin:
    def assertNoCacheInvalidation(self, menu_pool, clear_cache):
        self.assertFalse(menu_pool.clear.called, "menu_pool.clear() should not have been called")
        self.assertFalse(clear_cache.called, "clear_user_permission_cache() should not have been called")

    def assertCachesClearedFor(self, menu_pool, clear_cache, user):
        menu_pool.clear.assert_called_once_with(all=True)
        clear_cache.assert_called_once_with(user)


class UserGroupsRawSignalTests(PermissionCacheAssertionsMixin, CMSTestCase):
    """``m2m_changed`` on ``User.groups`` must ignore fixture loading events."""

    def setUp(self):
        super().setUp()
        self.user = self._create_user("m2m-user", is_staff=True)
        self.group = Group.objects.create(name="m2m-group")

    def send(self, action, reverse=False, **kwargs):
        """Mimic what Django sends for ``User.groups.through``."""
        permission_signals.user_m2m_changed(
            instance=self.group if reverse else self.user,
            action=action,
            reverse=reverse,
            model=User if reverse else Group,
            pk_set={self.user.pk if reverse else self.group.pk},
            using=DEFAULT_DB_ALIAS,
            **kwargs,
        )

    def test_raw_forward_event_is_ignored(self):
        with patched_permission_caches() as mocks:
            with self.assertNumQueries(0):
                self.send("pre_add", raw=True)
        self.assertNoCacheInvalidation(*mocks)

    def test_raw_reverse_event_is_ignored(self):
        # Without the guard this would query the users referenced by ``pk_set``.
        with patched_permission_caches() as mocks:
            with self.assertNumQueries(0):
                self.send("pre_remove", reverse=True, raw=True)
        self.assertNoCacheInvalidation(*mocks)

    def test_regular_forward_event_clears_caches(self):
        for action in ("pre_add", "pre_remove"):
            with self.subTest(action=action):
                with patched_permission_caches() as mocks:
                    self.send(action, raw=False)
                self.assertCachesClearedFor(*mocks, self.user)

    def test_regular_reverse_event_clears_caches(self):
        with patched_permission_caches() as mocks:
            self.send("pre_add", reverse=True, raw=False)
        self.assertCachesClearedFor(*mocks, self.user)

    def test_missing_raw_argument_clears_caches(self):
        """Django < 6.1 does not send ``raw`` at all; the default must not skip work."""
        with patched_permission_caches() as mocks:
            self.send("pre_add")
        self.assertCachesClearedFor(*mocks, self.user)

    def test_other_actions_are_still_ignored(self):
        for action in ("post_add", "post_remove", "pre_clear", "post_clear"):
            with self.subTest(action=action):
                with patched_permission_caches() as mocks:
                    self.send(action, raw=False)
                self.assertNoCacheInvalidation(*mocks)


class SaveRawSignalTests(PermissionCacheAssertionsMixin, CMSTestCase):
    """``pre_save``/``post_save`` receivers must ignore fixture loading events."""

    def setUp(self):
        super().setUp()
        self.user = self._create_user("raw-user", is_staff=True)
        self.group = Group.objects.create(name="raw-group")

    def assertIgnoresRaw(self, receiver, **kwargs):
        with patched_permission_caches() as mocks:
            with self.assertNumQueries(0):
                receiver(raw=True, **kwargs)
        self.assertNoCacheInvalidation(*mocks)

    def test_pre_save_user_ignores_raw(self):
        self.assertIgnoresRaw(permission_signals.pre_save_user, instance=self.user)

    def test_pre_save_group_ignores_raw(self):
        # Without the guard this would iterate ``instance.user_set.all()``.
        self.assertIgnoresRaw(permission_signals.pre_save_group, instance=self.group)

    def test_pre_save_pagepermission_ignores_raw(self):
        instance = PagePermission(user=self.user, group=self.group)
        self.assertIgnoresRaw(permission_signals.pre_save_pagepermission, instance=instance)

    def test_post_save_pagepermission_ignores_raw(self):
        instance = PagePermission(user=self.user, group=self.group, can_view=True)
        with patch.object(permission_signals, "invalidate_cms_page_cache") as invalidate:
            self.assertIgnoresRaw(
                permission_signals.post_save_pagepermission, instance=instance, using=DEFAULT_DB_ALIAS
            )
        self.assertFalse(invalidate.called)

    def test_pre_save_globalpagepermission_ignores_raw(self):
        instance = GlobalPagePermission(user=self.user, group=self.group)
        self.assertIgnoresRaw(permission_signals.pre_save_globalpagepermission, instance=instance)

    def test_post_save_user_ignores_raw(self):
        self.assertIgnoresRaw(permission_signals.post_save_user, instance=self.user, created=True)

    def test_post_save_user_group_ignores_raw(self):
        self.assertIgnoresRaw(permission_signals.post_save_user_group, instance=self.group, created=True)

    def test_pre_save_user_still_clears_caches(self):
        with patched_permission_caches() as mocks:
            permission_signals.pre_save_user(instance=self.user, raw=False)
        self.assertCachesClearedFor(*mocks, self.user)

    def test_pre_save_group_still_clears_caches(self):
        self.user.groups.add(self.group)
        with patched_permission_caches() as mocks:
            permission_signals.pre_save_group(instance=self.group, raw=False)
        self.assertCachesClearedFor(*mocks, self.user)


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


class LoadDataPermissionSignalTests(PermissionCacheAssertionsMixin, CMSTestCase):
    """End-to-end check of the ``loaddata`` path."""

    def _dump_users_and_groups(self):
        output = StringIO()
        call_command(
            "dumpdata",
            "auth.Group",
            f"{User._meta.app_label}.{User._meta.model_name}",
            indent=2,
            stdout=output,
        )
        handle, fixture = tempfile.mkstemp(suffix=".json")
        os.close(handle)
        self.addCleanup(os.unlink, fixture)
        with open(fixture, "w", encoding="utf-8") as fixture_file:
            fixture_file.write(output.getvalue())
        return fixture

    def test_loaddata_restores_user_groups(self):
        user = self._create_user("fixture-user", is_staff=True)
        group = Group.objects.create(name="fixture-group")
        user.groups.add(group)
        user_pk, group_pk = user.pk, group.pk

        fixture = self._dump_users_and_groups()
        user.delete()
        group.delete()

        with patched_permission_caches():
            call_command("loaddata", fixture, verbosity=0)

        reloaded = User.objects.get(pk=user_pk)
        self.assertEqual(list(reloaded.groups.values_list("pk", flat=True)), [group_pk])

    @unittest.skipUnless(M2M_CHANGED_SENDS_RAW, "Django < 6.1 does not forward raw=True to m2m_changed")
    def test_loaddata_does_not_invalidate_permission_caches(self):
        user = self._create_user("fixture-user", is_staff=True)
        group = Group.objects.create(name="fixture-group")
        user.groups.add(group)

        fixture = self._dump_users_and_groups()
        user.delete()
        group.delete()

        with patched_permission_caches() as mocks:
            call_command("loaddata", fixture, verbosity=0)
        self.assertNoCacheInvalidation(*mocks)


class UserSaveSignalTests(PermissionCacheAssertionsMixin, CMSTestCase):
    """Saving users must only invalidate caches when it can matter."""

    def setUp(self):
        super().setUp()
        self.user = self._create_user("login-user", is_staff=True)
        self.creator = self._create_user("creator", is_staff=True, is_superuser=True)

    def test_last_login_update_keeps_caches(self):
        with patched_permission_caches() as mocks:
            update_last_login(None, self.user)
        self.assertNoCacheInvalidation(*mocks)

    def test_other_field_updates_still_clear_caches(self):
        self.user.is_superuser = True
        with patched_permission_caches() as mocks:
            self.user.save(update_fields=["last_login", "is_superuser"])
        self.assertCachesClearedFor(*mocks, self.user)

    def test_created_user_is_not_saved_again(self):
        with current_user(self.creator), CaptureQueriesContext(connection) as queries:
            user = User.objects.create(**{User.USERNAME_FIELD: "created-user"})
        page_user = PageUser.objects.get(pk=user.pk)
        self.assertEqual(page_user.created_by, self.creator)
        user_updates = [
            query["sql"] for query in queries.captured_queries
            if query["sql"].startswith("UPDATE") and User._meta.db_table in query["sql"]
        ]
        self.assertEqual(user_updates, [])

    def test_created_group_is_not_saved_again(self):
        with current_user(self.creator), CaptureQueriesContext(connection) as queries:
            group = Group.objects.create(name="created-group")
        page_group = PageUserGroup.objects.get(pk=group.pk)
        self.assertEqual(page_group.created_by, self.creator)
        group_updates = [
            query["sql"] for query in queries.captured_queries
            if query["sql"].startswith("UPDATE") and Group._meta.db_table in query["sql"]
        ]
        self.assertEqual(group_updates, [])
