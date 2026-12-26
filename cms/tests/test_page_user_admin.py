from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_permission_codename, get_user_model
from django.contrib.auth.models import Group
from django.contrib.messages.storage.cookie import CookieStorage
from django.contrib.sites.models import Site
from django.core.exceptions import PermissionDenied
from django.forms.models import model_to_dict
from django.test.utils import override_settings

from cms.admin.permissionadmin import ViewRestrictionInlineAdmin
from cms.models import Page
from cms.models.permissionmodels import ACCESS_PAGE_AND_DESCENDANTS, PagePermission, PageUser
from cms.test_utils.testcases import CMSTestCase
from cms.utils.permissions import get_subordinate_groups, get_subordinate_users
from cms.utils.urlutils import admin_reverse


class PermissionsOnTestCase(CMSTestCase):

    def _user_exists(self, username=None):
        if PageUser.USERNAME_FIELD != "email":
            username = username or "perms-testuser"
        else:
            username = username or "perms-testuser@django-cms.org"
        query = {PageUser.USERNAME_FIELD: username}
        return PageUser.objects.filter(**query).exists()

    def _get_user_data(self, **kwargs):
        data = {
            'password1': 'changeme',
            'password2': 'changeme',
        }

        if PageUser.USERNAME_FIELD != "email":
            data[PageUser.USERNAME_FIELD] = "perms-testuser"
        else:
            data[PageUser.USERNAME_FIELD] = "perms-testuser@django-cms.org"

        data.update(**kwargs)
        return data

    def _get_delete_perm(self):
        return get_permission_codename('delete', get_user_model()._meta)


@override_settings(CMS_PERMISSION=True)
class PermissionsOnGlobalTest(PermissionsOnTestCase):
    """
    Tests all user interactions with the page user admin
    while permissions are set to True and user has
    global permissions.
    """

    def test_user_in_admin_index(self):
        endpoint = admin_reverse('app_list', args=['cms'])
        staff_user = self.get_staff_user_with_no_permissions()

        self.add_permission(staff_user, 'change_pageuser')
        self.add_global_permission(staff_user, can_change_permissions=True)

        with self.login_user_context(staff_user):
            response = self.client.get(endpoint)
            self.assertEqual(response.status_code, 200)
            self.assertContains(
                response,
                '<a href="/en/admin/cms/pageuser/">Users (page)</a>',
                html=True,
            )

        endpoint = self.get_admin_url(PageUser, 'changelist')

        with self.login_user_context(staff_user):
            response = self.client.get(endpoint)
            self.assertEqual(response.status_code, 200)

    def test_user_not_in_admin_index(self):
        staff_user = self.get_staff_user_with_no_permissions()
        endpoint = admin_reverse('app_list', args=['cms'])

        self.add_permission(staff_user, 'change_pageuser')
        self.add_global_permission(staff_user, can_change_permissions=False)

        with self.login_user_context(staff_user):
            response = self.client.get(endpoint)
            self.assertEqual(response.status_code, 404)

        endpoint = self.get_admin_url(PageUser, 'changelist')

        with self.login_user_context(staff_user):
            response = self.client.get(endpoint)
            self.assertEqual(response.status_code, 403)

    def test_user_can_add_user(self):
        endpoint = self.get_admin_url(PageUser, 'add')
        staff_user = self.get_staff_user_with_no_permissions()
        data = self._get_user_data()
        data['_addanother'] = '1'

        self.add_permission(staff_user, 'add_pageuser')
        self.add_permission(staff_user, 'change_pageuser')
        self.add_global_permission(staff_user, can_change_permissions=True)

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, data)
            self.assertRedirects(response, endpoint)
            self.assertTrue(self._user_exists())

    def test_user_cant_add_user(self):
        endpoint = self.get_admin_url(PageUser, 'add')
        staff_user = self.get_staff_user_with_no_permissions()
        data = self._get_user_data()

        self.add_permission(staff_user, 'add_pageuser')
        self.add_permission(staff_user, 'change_pageuser')
        self.add_global_permission(staff_user, can_change_permissions=False)

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, data)
            self.assertEqual(response.status_code, 403)
            self.assertFalse(self._user_exists())

    def test_user_can_change_user(self):
        user = self.get_staff_page_user()
        endpoint = self.get_admin_url(PageUser, 'change', user.pk)
        staff_user = self.get_staff_user_with_no_permissions()

        data = model_to_dict(user, exclude=['date_joined'])
        data['_continue'] = '1'
        data['date_joined_0'] = '2016-06-21'
        data['date_joined_1'] = '15:00:00'

        self.add_permission(staff_user, 'change_pageuser')
        self.add_global_permission(staff_user, can_change_permissions=True)

        if user.USERNAME_FIELD != "email":
            username = "perms-testuser2"
        else:
            username = "perms-testuser+2@django-cms.org"

        data[user.USERNAME_FIELD] = username

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, data)
            self.assertRedirects(response, endpoint)
            self.assertTrue(self._user_exists(username))

    def test_user_cant_change_user(self):
        user = self.get_staff_page_user()
        endpoint = self.get_admin_url(PageUser, 'change', user.pk)
        staff_user = self.get_staff_user_with_no_permissions()

        data = model_to_dict(user, exclude=['date_joined'])
        data['_continue'] = '1'
        data['date_joined_0'] = '2016-06-21'
        data['date_joined_1'] = '15:00:00'

        self.add_permission(staff_user, 'change_pageuser')
        self.add_global_permission(staff_user, can_change_permissions=False)

        if user.USERNAME_FIELD != "email":
            username = "perms-testuser2"
        else:
            username = "perms-testuser+2@django-cms.org"

        data[user.USERNAME_FIELD] = username

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, data)
            self.assertEqual(response.status_code, 403)
            self.assertFalse(self._user_exists(username))

    def test_user_can_delete_user(self):
        user = self.get_staff_page_user()
        endpoint = self.get_admin_url(PageUser, 'delete', user.pk)
        redirect_to = admin_reverse('index')
        staff_user = self.get_staff_user_with_no_permissions()
        data = {'post': 'yes'}

        self.add_permission(staff_user, self._get_delete_perm())
        self.add_permission(staff_user, 'delete_pageuser')
        self.add_global_permission(staff_user, can_change_permissions=True)

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, data)
            self.assertRedirects(response, redirect_to)
            self.assertFalse(self._user_exists())

    def test_user_cant_delete_user(self):
        user = self.get_staff_page_user()
        endpoint = self.get_admin_url(PageUser, 'delete', user.pk)
        staff_user = self.get_staff_user_with_no_permissions()
        data = {'post': 'yes'}

        self.add_permission(staff_user, self._get_delete_perm())
        self.add_permission(staff_user, 'delete_pageuser')
        self.add_global_permission(staff_user, can_change_permissions=False)

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, data)
            self.assertEqual(response.status_code, 403)
            self.assertTrue(self._user_exists())


@override_settings(CMS_PERMISSION=True)
class PermissionsOnPageTest(PermissionsOnTestCase):
    """
    Tests all user interactions with the page user admin
    while permissions are set to True and user has
    page permissions.
    """

    def setUp(self):
        self._permissions_page = self.get_permissions_test_page()

    def test_user_in_admin_index(self):
        endpoint = admin_reverse('app_list', args=['cms'])
        staff_user = self.get_staff_user_with_no_permissions()

        self.add_permission(staff_user, 'change_pageuser')
        self.add_page_permission(
            staff_user,
            self._permissions_page,
            can_change_permissions=True,
        )

        with self.login_user_context(staff_user):
            response = self.client.get(endpoint)
            self.assertEqual(response.status_code, 200)
            self.assertContains(
                response,
                '<a href="/en/admin/cms/pageuser/">Users (page)</a>',
                html=True,
            )

        endpoint = self.get_admin_url(PageUser, 'changelist')

        with self.login_user_context(staff_user):
            response = self.client.get(endpoint)
            self.assertEqual(response.status_code, 200)

    def test_user_not_in_admin_index(self):
        staff_user = self.get_staff_user_with_no_permissions()
        endpoint = admin_reverse('app_list', args=['cms'])

        self.add_permission(staff_user, 'change_pageuser')
        self.add_page_permission(
            staff_user,
            self._permissions_page,
            can_change_permissions=False,
        )

        with self.login_user_context(staff_user):
            response = self.client.get(endpoint)
            self.assertEqual(response.status_code, 404)

        endpoint = self.get_admin_url(PageUser, 'changelist')

        with self.login_user_context(staff_user):
            response = self.client.get(endpoint)
            self.assertEqual(response.status_code, 403)

    def test_user_can_add_user(self):
        """
        User can add new users if can_change_permissions
        is set to True.
        """
        endpoint = self.get_admin_url(PageUser, 'add')
        staff_user = self.get_staff_user_with_no_permissions()
        data = self._get_user_data()
        data['_addanother'] = '1'

        self.add_permission(staff_user, 'add_pageuser')
        self.add_permission(staff_user, 'change_pageuser')
        self.add_page_permission(
            staff_user,
            self._permissions_page,
            can_change_permissions=True,
        )

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, data)
            self.assertRedirects(response, endpoint)
            self.assertTrue(self._user_exists())

    def test_user_cant_add_user(self):
        """
        User can't add new users if can_change_permissions
        is set to False.
        """
        endpoint = self.get_admin_url(PageUser, 'add')
        staff_user = self.get_staff_user_with_no_permissions()
        data = self._get_user_data()

        self.add_permission(staff_user, 'add_pageuser')
        self.add_permission(staff_user, 'change_pageuser')
        self.add_page_permission(
            staff_user,
            self._permissions_page,
            can_change_permissions=False,
        )

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, data)
            self.assertEqual(response.status_code, 403)
            self.assertFalse(self._user_exists())

    def test_user_can_change_subordinate(self):
        """
        User can change users he created if can_change_permissions
        is set to True.
        """
        staff_user = self.get_staff_user_with_no_permissions()
        subordinate = self.get_staff_page_user(created_by=staff_user)
        endpoint = self.get_admin_url(PageUser, 'change', subordinate.pk)

        data = model_to_dict(subordinate, exclude=['date_joined'])
        data['_continue'] = '1'
        data['date_joined_0'] = '2016-06-21'
        data['date_joined_1'] = '15:00:00'

        self.add_permission(staff_user, 'change_pageuser')
        self.add_page_permission(
            staff_user,
            self._permissions_page,
            can_change_permissions=True,
        )

        if subordinate.USERNAME_FIELD != "email":
            username = "perms-testuser2"
        else:
            username = "perms-testuser+2@django-cms.org"

        data[subordinate.USERNAME_FIELD] = username

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, data)
            self.assertRedirects(response, endpoint)
            self.assertTrue(self._user_exists(username))

    def test_user_cant_change_subordinate(self):
        """
        User cant change users he created if can_change_permissions
        is set to False.
        """
        staff_user = self.get_staff_user_with_no_permissions()
        subordinate = self.get_staff_page_user(created_by=staff_user)
        endpoint = self.get_admin_url(PageUser, 'change', subordinate.pk)

        data = model_to_dict(subordinate, exclude=['date_joined'])
        data['_continue'] = '1'
        data['date_joined_0'] = '2016-06-21'
        data['date_joined_1'] = '15:00:00'

        self.add_permission(staff_user, 'change_pageuser')
        self.add_page_permission(
            staff_user,
            self._permissions_page,
            can_change_permissions=False,
        )

        if subordinate.USERNAME_FIELD != "email":
            username = "perms-testuser2"
        else:
            username = "perms-testuser+2@django-cms.org"

        data[subordinate.USERNAME_FIELD] = username

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, data)
            self.assertEqual(response.status_code, 403)
            self.assertFalse(self._user_exists(username))

    def test_user_cant_change_self(self):
        """
        User cant change his own user,
        even with can_change_permissions set to True.
        """
        admin = self.get_superuser()
        staff_user = self.get_staff_page_user(created_by=admin)
        endpoint = self.get_admin_url(PageUser, 'change', staff_user.pk)
        redirect_to = admin_reverse('index')

        data = model_to_dict(staff_user, exclude=['date_joined'])
        data['_continue'] = '1'
        data['date_joined_0'] = '2016-06-21'
        data['date_joined_1'] = '15:00:00'

        self.add_permission(staff_user, 'change_pageuser')
        self.add_page_permission(
            staff_user,
            self._permissions_page,
            can_change_permissions=True,
        )

        if staff_user.USERNAME_FIELD != "email":
            username = "perms-testuser2"
        else:
            username = "perms-testuser+2@django-cms.org"

        data[staff_user.USERNAME_FIELD] = username

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, data)
            self.assertRedirects(response, redirect_to)
            msgs = CookieStorage(response)._decode(response.cookies['messages'].value)
            self.assertTrue(msgs[0], PageUser._meta.verbose_name)
            self.assertTrue(msgs[0], 'ID "%s"' % staff_user.pk)
            self.assertFalse(self._user_exists(username))

    def test_user_cant_change_others(self):
        """
        User cant change a users created by another user,
        even with can_change_permissions set to True.
        """
        admin = self.get_superuser()
        staff_user = self.get_staff_user_with_no_permissions()
        staff_user_2 = self.get_staff_page_user(created_by=admin)
        endpoint = self.get_admin_url(PageUser, 'change', staff_user_2.pk)
        redirect_to = admin_reverse('index')

        data = model_to_dict(staff_user_2, exclude=['date_joined'])
        data['_continue'] = '1'
        data['date_joined_0'] = '2016-06-21'
        data['date_joined_1'] = '15:00:00'

        self.add_permission(staff_user, 'change_pageuser')
        self.add_page_permission(
            staff_user,
            self._permissions_page,
            can_change_permissions=True,
        )

        if staff_user_2.USERNAME_FIELD != "email":
            username = "perms-testuser2"
        else:
            username = "perms-testuser+2@django-cms.org"

        data[staff_user_2.USERNAME_FIELD] = username

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, data)
            self.assertRedirects(response, redirect_to)
            msgs = CookieStorage(response)._decode(response.cookies['messages'].value)
            self.assertTrue(msgs[0], PageUser._meta.verbose_name)
            self.assertTrue(msgs[0], 'ID "%s"' % staff_user_2.pk)
            self.assertFalse(self._user_exists(username))

    def test_user_can_delete_subordinate(self):
        """
        User can delete users he created if can_change_permissions
        is set to True.
        """
        staff_user = self.get_staff_user_with_no_permissions()
        subordinate = self.get_staff_page_user(created_by=staff_user)
        endpoint = self.get_admin_url(PageUser, 'delete', subordinate.pk)
        redirect_to = admin_reverse('index')
        data = {'post': 'yes'}

        self.add_permission(staff_user, self._get_delete_perm())
        self.add_permission(staff_user, 'delete_pageuser')
        self.add_page_permission(
            staff_user,
            self._permissions_page,
            can_change_permissions=True,
        )

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, data)
            self.assertRedirects(response, redirect_to)
            self.assertFalse(self._user_exists())

    def test_user_cant_delete_subordinate(self):
        """
        User cant delete users he created if can_change_permissions
        is set to False.
        """
        staff_user = self.get_staff_user_with_no_permissions()
        subordinate = self.get_staff_page_user(created_by=staff_user)
        endpoint = self.get_admin_url(PageUser, 'delete', subordinate.pk)
        data = {'post': 'yes'}

        self.add_permission(staff_user, self._get_delete_perm())
        self.add_permission(staff_user, 'delete_pageuser')
        self.add_page_permission(
            staff_user,
            self._permissions_page,
            can_change_permissions=False,
        )

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, data)
            self.assertEqual(response.status_code, 403)
            self.assertTrue(self._user_exists())

    def test_user_cant_delete_self(self):
        """
        User cant delete his own user,
        even with can_change_permissions set to True.
        """
        admin = self.get_superuser()
        staff_user = self.get_staff_page_user(created_by=admin)
        endpoint = self.get_admin_url(PageUser, 'delete', staff_user.pk)
        redirect_to = admin_reverse('index')
        data = {'post': 'yes'}

        self.add_permission(staff_user, self._get_delete_perm())
        self.add_permission(staff_user, 'delete_pageuser')
        self.add_page_permission(
            staff_user,
            self._permissions_page,
            can_change_permissions=True,
        )

        with self.login_user_context(staff_user):
            username = getattr(staff_user, staff_user.USERNAME_FIELD)
            response = self.client.post(endpoint, data)
            self.assertRedirects(response, redirect_to)
            msgs = CookieStorage(response)._decode(response.cookies['messages'].value)
            self.assertTrue(msgs[0], PageUser._meta.verbose_name)
            self.assertTrue(msgs[0], 'ID "%s"' % staff_user.pk)
            self.assertTrue(self._user_exists(username))

    def test_user_cant_delete_others(self):
        """
        User cant delete a user created by another user,
        even with can_change_permissions set to True.
        """
        admin = self.get_superuser()
        staff_user = self.get_staff_user_with_no_permissions()
        staff_user_2 = self.get_staff_page_user(created_by=admin)
        endpoint = self.get_admin_url(PageUser, 'delete', staff_user_2.pk)
        redirect_to = admin_reverse('index')

        data = {'post': 'yes'}

        self.add_permission(staff_user, self._get_delete_perm())
        self.add_permission(staff_user, 'delete_pageuser')
        self.add_page_permission(
            staff_user,
            self._permissions_page,
            can_change_permissions=True,
        )

        with self.login_user_context(staff_user):
            username = getattr(staff_user_2, staff_user_2.USERNAME_FIELD)
            response = self.client.post(endpoint, data)
            self.assertRedirects(response, redirect_to)
            msgs = CookieStorage(response)._decode(response.cookies['messages'].value)
            self.assertTrue(msgs[0], PageUser._meta.verbose_name)
            self.assertTrue(msgs[0], 'ID "%s"' % staff_user_2.pk)
            self.assertTrue(self._user_exists(username))


@override_settings(CMS_PERMISSION=True)
class SuperuserProtectionTest(PermissionsOnTestCase):
    """
    A superuser is nobody's subordinate. A staff user holding the cms user
    permissions plus can_change_permissions must not be able to manage - and
    thereby take over - a superuser account.
    """

    def _get_superuser_page_user(self):
        parent_link_field = list(PageUser._meta.parents.values())[0]
        user = self._create_user('perms-superuser', is_staff=True, is_superuser=True)
        data = model_to_dict(user, exclude=['groups', 'user_permissions'])
        data[parent_link_field.name] = user
        data['created_by'] = user
        page_user = PageUser.objects.create(**data)
        page_user.set_password('original-password')
        page_user.save()
        return page_user

    def _get_delegated_admin(self):
        staff_user = self.get_staff_user_with_no_permissions()
        self.add_permission(staff_user, 'change_pageuser')
        self.add_permission(staff_user, 'delete_pageuser')
        self.add_permission(staff_user, self._get_delete_perm())
        self.add_global_permission(staff_user, can_change_permissions=True)
        return staff_user

    def test_superuser_not_subordinate_to_delegated_admin(self):
        site = Site.objects.get_current()
        superuser = self._get_superuser_page_user()
        staff_user = self._get_delegated_admin()

        subordinates = get_subordinate_users(staff_user, site)
        self.assertNotIn(superuser.pk, subordinates.values_list('pk', flat=True))

    def test_superuser_sees_superuser_as_subordinate(self):
        site = Site.objects.get_current()
        superuser = self._get_superuser_page_user()

        subordinates = get_subordinate_users(self.get_superuser(), site)
        self.assertIn(superuser.pk, subordinates.values_list('pk', flat=True))

    def test_superuser_hidden_from_changelist(self):
        superuser = self._get_superuser_page_user()
        staff_user = self._get_delegated_admin()
        endpoint = self.get_admin_url(PageUser, 'changelist')

        with self.login_user_context(staff_user):
            response = self.client.get(endpoint)
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(
                response,
                getattr(superuser, superuser.USERNAME_FIELD),
            )

    def test_delegated_admin_cant_open_superuser_change_view(self):
        superuser = self._get_superuser_page_user()
        staff_user = self._get_delegated_admin()
        endpoint = self.get_admin_url(PageUser, 'change', superuser.pk)

        with self.login_user_context(staff_user):
            response = self.client.get(endpoint)
            self.assertEqual(response.status_code, 302)

    def test_delegated_admin_cant_change_superuser_password(self):
        superuser = self._get_superuser_page_user()
        staff_user = self._get_delegated_admin()
        endpoint = self.get_admin_url(PageUser, 'change', superuser.pk)
        endpoint = endpoint.replace('/change/', '/password/')

        data = {
            'password1': 'hijacked-password',
            'password2': 'hijacked-password',
            'usable_password': 'true',
        }

        with self.login_user_context(staff_user):
            # 404 rather than 403: the superuser is not in the admin's
            # queryset at all, so it does not even leak its existence.
            self.assertEqual(self.client.get(endpoint).status_code, 404)
            self.assertEqual(self.client.post(endpoint, data).status_code, 404)

        superuser.refresh_from_db()
        self.assertFalse(superuser.check_password('hijacked-password'))
        self.assertTrue(superuser.check_password('original-password'))

    def test_admin_denies_change_permission_on_superuser(self):
        """
        Second line of defence, for the case where the admin's queryset is
        widened again: the object level checks refuse a superuser outright.
        """
        superuser = self._get_superuser_page_user()
        staff_user = self._get_delegated_admin()
        model_admin = admin.site._registry[PageUser]
        request = self.get_request()
        request.user = staff_user

        self.assertFalse(model_admin.has_change_permission(request, superuser))
        self.assertFalse(model_admin.has_view_permission(request, superuser))
        self.assertFalse(model_admin.has_delete_permission(request, superuser))

        with self.assertRaises(PermissionDenied):
            with patch.object(model_admin, 'get_object', return_value=superuser):
                model_admin.user_change_password(request, str(superuser.pk))

    def test_superuser_can_change_superuser_password(self):
        superuser = self._get_superuser_page_user()
        endpoint = self.get_admin_url(PageUser, 'change', superuser.pk)
        endpoint = endpoint.replace('/change/', '/password/')

        data = {
            'password1': 'a-new-password',
            'password2': 'a-new-password',
            'usable_password': 'true',
        }

        with self.login_user_context(self.get_superuser()):
            self.assertEqual(self.client.get(endpoint).status_code, 200)
            self.assertEqual(self.client.post(endpoint, data).status_code, 302)

        superuser.refresh_from_db()
        self.assertTrue(superuser.check_password('a-new-password'))

    def test_delegated_admin_cant_delete_superuser(self):
        superuser = self._get_superuser_page_user()
        staff_user = self._get_delegated_admin()
        endpoint = self.get_admin_url(PageUser, 'delete', superuser.pk)

        with self.login_user_context(staff_user):
            response = self.client.post(endpoint, {'post': 'yes'})
            self.assertEqual(response.status_code, 302)

        self.assertTrue(PageUser.objects.filter(pk=superuser.pk).exists())


@override_settings(CMS_PERMISSION=True)
class ViewRestrictionSubordinateTest(PermissionsOnTestCase):
    """
    A view restriction may name any user or group. It must therefore not make
    its recipient subordinate: a manager could otherwise restrict a page to an
    arbitrary account and then manage - and take over - that account.
    """

    def setUp(self):
        from cms.api import create_page

        self.site = Site.objects.get_current()
        root = create_page('root', 'nav_playground.html', 'en')
        self.page = create_page('child', 'nav_playground.html', 'en', parent=root)
        self.manager = self.get_staff_user_with_no_permissions()
        for codename in (
            'change_page', 'change_pageuser', 'change_pageusergroup',
            'add_pagepermission', 'change_pagepermission', 'delete_pagepermission',
        ):
            self.add_permission(self.manager, codename)
        self.add_page_permission(
            self.manager, self.page, can_change=True, can_change_permissions=True,
        )
        # A non-superuser administrator far above the manager.
        self.outsider = self.get_staff_page_user()
        self.outsider.set_password('original-password')
        self.outsider.save()
        self.add_global_permission(
            self.outsider, can_change=True, can_publish=True, can_change_permissions=True,
        )
        self.group = Group.objects.create(name='outsiders')

    def _subordinate_users(self):
        return get_subordinate_users(self.manager, self.site).values_list('pk', flat=True)

    def _subordinate_groups(self):
        return get_subordinate_groups(self.manager, self.site).values_list('pk', flat=True)

    def _view_restriction_formset(self, instance=None, **recipient):
        inline = ViewRestrictionInlineAdmin(Page, admin.site)
        request = self.get_request('/en/admin/')
        request.user = self.manager
        formset_class = inline.get_formset(request, self.page)
        prefix = formset_class.get_default_prefix()
        data = {
            f'{prefix}-TOTAL_FORMS': 1,
            f'{prefix}-INITIAL_FORMS': 1 if instance else 0,
            f'{prefix}-MIN_NUM_FORMS': 0,
            f'{prefix}-MAX_NUM_FORMS': 1000,
            f'{prefix}-0-page': self.page.pk,
            f'{prefix}-0-grant_on': ACCESS_PAGE_AND_DESCENDANTS,
            f'{prefix}-0-can_view': 'on',
        }
        if instance:
            data[f'{prefix}-0-id'] = instance.pk
        data.update({f'{prefix}-0-{field}': value.pk for field, value in recipient.items()})
        return formset_class(data, instance=self.page)

    def test_view_restriction_does_not_make_user_subordinate(self):
        formset = self._view_restriction_formset(user=self.outsider)
        self.assertTrue(formset.is_valid(), formset.errors)
        formset.save()

        self.assertTrue(PagePermission.objects.filter(user=self.outsider.pk, can_view=True).exists())
        self.assertNotIn(self.outsider.pk, self._subordinate_users())

    def test_view_restriction_does_not_make_group_subordinate(self):
        formset = self._view_restriction_formset(group=self.group)
        self.assertTrue(formset.is_valid(), formset.errors)
        formset.save()

        self.assertTrue(PagePermission.objects.filter(group=self.group, can_view=True).exists())
        self.assertNotIn(self.group.pk, self._subordinate_groups())

    def test_editing_grant_still_makes_subordinate(self):
        self.add_page_permission(self.outsider, self.page, can_change=True)
        self.add_page_permission(None, self.page, group=self.group, can_change=True)

        self.assertIn(self.outsider.pk, self._subordinate_users())
        self.assertIn(self.group.pk, self._subordinate_groups())

    def test_view_restriction_with_editing_rights_still_makes_subordinate(self):
        self.add_page_permission(self.outsider, self.page, can_change=True, can_view=True)

        self.assertIn(self.outsider.pk, self._subordinate_users())

    def test_view_restriction_with_editing_rights_only_moves_to_subordinates(self):
        subordinate = self._create_user('subordinate', is_staff=True)
        row = self.add_page_permission(
            subordinate, self.page, can_change=True, can_view=True,
            grant_on=ACCESS_PAGE_AND_DESCENDANTS,
        )

        for recipient in ({'user': self.outsider}, {'group': self.group}):
            with self.subTest(recipient=recipient):
                formset = self._view_restriction_formset(row, **recipient)
                self.assertFalse(formset.is_valid())
                row.refresh_from_db()
                self.assertEqual(row.user_id, subordinate.pk)
                self.assertIsNone(row.group_id)
        self.assertNotIn(self.outsider.pk, self._subordinate_users())

    def test_manager_cant_take_over_user_named_in_view_restriction(self):
        formset = self._view_restriction_formset(user=self.outsider)
        self.assertTrue(formset.is_valid(), formset.errors)
        formset.save()
        endpoint = self.get_admin_url(PageUser, 'change', self.outsider.pk)
        data = {
            'password1': 'hijacked-password',
            'password2': 'hijacked-password',
            'usable_password': 'true',
        }

        with self.login_user_context(self.manager):
            self.assertEqual(self.client.get(endpoint).status_code, 302)
            endpoint = endpoint.replace('/change/', '/password/')
            self.assertEqual(self.client.get(endpoint).status_code, 404)
            self.assertEqual(self.client.post(endpoint, data).status_code, 404)

        self.outsider.refresh_from_db()
        self.assertTrue(self.outsider.check_password('original-password'))
