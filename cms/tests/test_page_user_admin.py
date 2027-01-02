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
from cms.api import create_page
from cms.models import Page
from cms.models.permissionmodels import (
    ACCESS_CHILDREN,
    ACCESS_DESCENDANTS,
    ACCESS_PAGE,
    ACCESS_PAGE_AND_DESCENDANTS,
    GlobalPagePermission,
    PagePermission,
    PageUser,
    PageUserGroup,
)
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
        # The outsider holds a global permission and is never subordinate: use
        # an account whose only permission lies within the manager's pages.
        editor = self._create_user('editor', is_staff=True)
        self.add_page_permission(editor, self.page, can_change=True)
        self.add_page_permission(None, self.page, group=self.group, can_change=True)

        self.assertIn(editor.pk, self._subordinate_users())
        self.assertIn(self.group.pk, self._subordinate_groups())

    def test_view_restriction_with_editing_rights_still_makes_subordinate(self):
        editor = self._create_user('editor', is_staff=True)
        self.add_page_permission(editor, self.page, can_change=True, can_view=True)

        self.assertIn(editor.pk, self._subordinate_users())

    def test_editing_grant_does_not_make_global_permission_holder_subordinate(self):
        self.add_page_permission(self.outsider, self.page, can_change=True)

        self.assertNotIn(self.outsider.pk, self._subordinate_users())

    def _created_user(self, username):
        parent_link_field = list(PageUser._meta.parents.values())[0]
        user = self._create_user(username, is_staff=True)
        data = model_to_dict(user, exclude=['groups', 'user_permissions'])
        data[parent_link_field.name] = user
        data['created_by'] = self.manager
        return PageUser.objects.create(**data)

    def test_view_restriction_keeps_created_user_subordinate(self):
        # Naming an account the manager created in a view restriction must not
        # take it out of the manager's hands.
        created = self._created_user('created')
        self.assertIn(created.pk, self._subordinate_users())

        formset = self._view_restriction_formset(user=created)
        self.assertTrue(formset.is_valid(), formset.errors)
        formset.save()

        self.assertIn(created.pk, self._subordinate_users())

    def test_view_restriction_keeps_created_group_subordinate(self):
        created = PageUserGroup.objects.create(name='created', created_by=self.manager)
        self.assertIn(created.pk, self._subordinate_groups())

        formset = self._view_restriction_formset(group=created)
        self.assertTrue(formset.is_valid(), formset.errors)
        formset.save()

        self.assertIn(created.pk, self._subordinate_groups())

    def test_view_restriction_beyond_managed_pages_ends_created_subordination(self):
        # Read access to a page the manager does not manage is a right the
        # manager must not gain by taking over the account.
        created = self._created_user('created')
        group = PageUserGroup.objects.create(name='created', created_by=self.manager)
        root = self.page.get_parent_page()
        for recipient in ({'user': created}, {'user': None, 'group': group}):
            PagePermission.objects.create(
                page=root, grant_on=ACCESS_PAGE, can_view=True,
                **{flag: False for flag in PagePermission.get_all_permissions() if flag != 'can_view'},
                **recipient,
            )

        self.assertNotIn(created.pk, self._subordinate_users())
        self.assertNotIn(group.pk, self._subordinate_groups())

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


class SubordinatesTestMixin:

    def _get_page_user(self, username, created_by=None):
        parent_link_field = list(PageUser._meta.parents.values())[0]
        user = self._create_user(username, is_staff=True)
        data = model_to_dict(user, exclude=['groups', 'user_permissions'])
        data[parent_link_field.name] = user
        data['created_by'] = created_by or self.get_superuser()
        page_user = PageUser.objects.create(**data)
        page_user.set_password('original-password')
        page_user.save()
        return page_user

    def _get_password_url(self, user):
        change_url = self.get_admin_url(PageUser, 'change', user.pk)
        self.assertTrue(change_url.endswith('/change/'))
        return change_url[:-len('change/')] + 'password/'

    def _assign_groups(self, target, *groups):
        """Lets the manager submit the account's change form with the groups selected."""
        data = model_to_dict(target, exclude=['date_joined', 'groups', 'user_permissions'])
        data = {key: value for key, value in data.items() if value is not None}
        data['_continue'] = '1'
        data['date_joined_0'] = '2016-06-21'
        data['date_joined_1'] = '15:00:00'
        data['groups'] = [group.pk for group in groups]

        with self.login_user_context(self.manager):
            return self.client.post(self.get_admin_url(PageUser, 'change', target.pk), data)

    def _global_grant(self, sites, **kwargs):
        grant = GlobalPagePermission.objects.create(can_change=True, **kwargs)
        grant.sites.set(sites)
        return grant

    def _subordinate_user_ids(self, site=None):
        return set(get_subordinate_users(self.manager, site or self.site1).values_list('pk', flat=True))

    def _subordinate_group_ids(self):
        return set(get_subordinate_groups(self.manager, self.site1).values_list('pk', flat=True))


@override_settings(CMS_PERMISSION=True)
class SiteScopedSubordinatesTest(SubordinatesTestMixin, PermissionsOnTestCase):
    """
    Global permissions on one site put a user at the top of the hierarchy of
    that site only. Accounts and groups holding permissions on another site -
    or on all sites - are not subordinate: being able to manage such an account
    (set its password, for one) means taking over its rights on a site the
    manager has no authority on.
    """

    def setUp(self):
        self.site1 = Site.objects.get_current()
        self.site2 = Site.objects.create(domain='site2.example.com', name='site2')
        self.manager = self._create_user('site1-manager', is_staff=True)
        self.add_permission(self.manager, 'change_pageuser')
        self.add_permission(self.manager, 'delete_pageuser')
        self.add_permission(self.manager, self._get_delete_perm())
        self.manager_grant = GlobalPagePermission.objects.create(
            user=self.manager, can_change=True, can_change_permissions=True,
        )
        self.manager_grant.sites.set([self.site1])

    def test_user_with_global_permission_on_other_site_not_subordinate(self):
        target = self._get_page_user('site2-user')
        self._global_grant([self.site2], user=target)
        self.assertNotIn(target.pk, self._subordinate_user_ids())

    def test_user_with_global_permission_on_all_sites_not_subordinate(self):
        target = self._get_page_user('all-sites-user')
        self._global_grant([], user=target)
        self.assertNotIn(target.pk, self._subordinate_user_ids())

    def test_user_with_global_permission_on_both_sites_not_subordinate(self):
        target = self._get_page_user('both-sites-user')
        self._global_grant([self.site1, self.site2], user=target)
        self.assertNotIn(target.pk, self._subordinate_user_ids())

    def test_user_with_page_permission_on_other_site_not_subordinate(self):
        target = self._get_page_user('site2-page-user')
        page = create_page('site2 page', 'nav_playground.html', 'de', site=self.site2)
        self.add_page_permission(target, page, can_change=True)
        self.assertNotIn(target.pk, self._subordinate_user_ids())

    def test_cannot_assign_own_group_with_permission_on_other_site(self):
        # Being a member of a group does not give the authority to hand its
        # rights on a site the manager does not manage to another account.
        global_group = Group.objects.create(name='site2 global')
        self._global_grant([self.site2], group=global_group)
        all_sites_group = Group.objects.create(name='all sites global')
        self._global_grant([], group=all_sites_group)
        page_group = Group.objects.create(name='site2 page')
        page = create_page('site2 page', 'nav_playground.html', 'de', site=self.site2)
        self.add_page_permission(None, page, group=page_group, can_change=True)

        groups = (global_group, all_sites_group, page_group)
        self.manager.groups.add(*groups)
        targets = [self._get_page_user(f'target-{group.pk}') for group in groups]

        for group, target in zip(groups, targets, strict=True):
            with self.subTest(group=group.name):
                response = self._assign_groups(target, group)

                self.assertEqual(response.status_code, 200)
                self.assertIn('groups', response.context['adminform'].form.errors)
                self.assertFalse(target.groups.exists())
                self.assertIn(target.pk, self._subordinate_user_ids())

    def test_can_assign_own_group_within_managed_site(self):
        plain_group = Group.objects.create(name='no cms permissions')
        global_group = Group.objects.create(name='site1 global')
        self._global_grant([self.site1], group=global_group)
        self.manager.groups.add(plain_group, global_group)
        target = self._get_page_user('target')

        response = self._assign_groups(target, plain_group, global_group)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(set(target.groups.all()), {plain_group, global_group})
        self.assertIn(target.pk, self._subordinate_user_ids())

    def test_user_with_group_permission_on_other_site_not_subordinate(self):
        target = self._get_page_user('site2-group-user')
        global_group = Group.objects.create(name='site2 global')
        self._global_grant([self.site2], group=global_group)
        page_group = Group.objects.create(name='site2 page')
        page = create_page('site2 page', 'nav_playground.html', 'de', site=self.site2)
        self.add_page_permission(None, page, group=page_group, can_change=True)
        bystander = self._get_page_user('site2-page-group-user')
        target.groups.add(global_group)
        bystander.groups.add(page_group)

        subordinates = self._subordinate_user_ids()
        self.assertNotIn(target.pk, subordinates)
        self.assertNotIn(bystander.pk, subordinates)
        groups = self._subordinate_group_ids()
        self.assertNotIn(global_group.pk, groups)
        self.assertNotIn(page_group.pk, groups)

    def test_users_within_managed_site_stay_subordinate(self):
        global_user = self._get_page_user('site1-global-user')
        self._global_grant([self.site1], user=global_user)
        page_user = self._get_page_user('site1-page-user')
        page = create_page('site1 page', 'nav_playground.html', 'en', site=self.site1)
        self.add_page_permission(page_user, page, can_change=True)
        unassigned = self._get_page_user('unassigned-user')
        group = Group.objects.create(name='site1 group')
        self._global_grant([self.site1], group=group)

        subordinates = self._subordinate_user_ids()
        self.assertIn(global_user.pk, subordinates)
        self.assertIn(page_user.pk, subordinates)
        self.assertIn(unassigned.pk, subordinates)
        self.assertIn(group.pk, self._subordinate_group_ids())

    def test_permission_rows_granting_nothing_keep_holder_subordinate(self):
        # A row with every flag disabled hands no right on the other site.
        target = self._get_page_user('site2-empty-user')
        group = Group.objects.create(name='site2 empty group')
        page = create_page('site2 page', 'nav_playground.html', 'de', site=self.site2)
        no_rights = dict.fromkeys(PagePermission.get_all_permissions(), False)
        self.add_page_permission(target, page, **no_rights)
        self.add_page_permission(None, page, group=group, **no_rights)
        grant = GlobalPagePermission.objects.create(user=target, can_recover_page=False, **no_rights)
        grant.sites.set([self.site2])

        self.assertIn(target.pk, self._subordinate_user_ids())
        self.assertIn(group.pk, self._subordinate_group_ids())

        # Any single flag is a right the manager has no authority on.
        grant.can_recover_page = True
        grant.save()
        self.assertNotIn(target.pk, self._subordinate_user_ids())

    def test_manager_of_all_sites_sees_users_of_every_site(self):
        target = self._get_page_user('site2-user')
        self._global_grant([self.site2], user=target)
        everywhere = self._get_page_user('all-sites-user')
        self._global_grant([], user=everywhere)
        group = Group.objects.create(name='site2 group')
        self._global_grant([self.site2], group=group)

        self.manager_grant.sites.clear()

        for site in (self.site1, self.site2):
            subordinates = self._subordinate_user_ids(site)
            self.assertIn(target.pk, subordinates)
            self.assertIn(everywhere.pk, subordinates)
        self.assertIn(group.pk, self._subordinate_group_ids())

    def test_manager_of_both_sites_sees_users_of_both(self):
        target = self._get_page_user('site2-user')
        self._global_grant([self.site2], user=target)
        self._global_grant([self.site2], user=self.manager, can_change_permissions=True)
        self.assertIn(target.pk, self._subordinate_user_ids())

    def test_cannot_take_over_account_of_other_site(self):
        target = self._get_page_user('site2-user')
        self._global_grant([self.site2], user=target, can_change_permissions=True)
        change_url = self.get_admin_url(PageUser, 'change', target.pk)
        password_url = self._get_password_url(target)
        delete_url = self.get_admin_url(PageUser, 'delete', target.pk)
        data = {'password1': 'taken-over-123', 'password2': 'taken-over-123'}

        with self.login_user_context(self.manager):
            response = self.client.get(self.get_admin_url(PageUser, 'changelist'))
            self.assertEqual(response.status_code, 200)
            self.assertNotIn(target.pk, [obj.pk for obj in response.context['cl'].result_list])
            self.assertNotEqual(self.client.get(change_url).status_code, 200)
            self.assertNotEqual(self.client.post(password_url, data).status_code, 200)
            self.client.post(delete_url, {'post': 'yes'})

        target = PageUser.objects.get(pk=target.pk)
        self.assertTrue(target.check_password('original-password'))

    def test_can_still_manage_account_of_own_site(self):
        target = self._get_page_user('site1-user')
        self._global_grant([self.site1], user=target)
        password_url = self._get_password_url(target)
        data = {'password1': 'changed-by-manager-123', 'password2': 'changed-by-manager-123'}

        with self.login_user_context(self.manager):
            self.assertEqual(self.client.post(password_url, data).status_code, 302)

        target = PageUser.objects.get(pk=target.pk)
        self.assertTrue(target.check_password('changed-by-manager-123'))


@override_settings(CMS_PERMISSION=True)
class PageScopedSubordinatesTest(SubordinatesTestMixin, PermissionsOnTestCase):
    """
    A manager whose authority comes from a page permission manages the users
    and groups of that part of the page tree. Accounts and groups also holding
    permissions beyond it - a global permission, or a page permission higher
    up, in another branch or on another site - are not subordinate.
    """

    def setUp(self):
        self.site1 = Site.objects.get_current()
        self.site2 = Site.objects.create(domain='site2.example.com', name='site2')
        self.root = create_page('root', 'nav_playground.html', 'en', site=self.site1)
        self.branch = create_page('branch', 'nav_playground.html', 'en', parent=self.root)
        self.leaf = create_page('leaf', 'nav_playground.html', 'en', parent=self.branch)
        self.other_branch = create_page('other branch', 'nav_playground.html', 'en', parent=self.root)
        self.site2_page = create_page('site2 page', 'nav_playground.html', 'de', site=self.site2)

        self.manager = self._create_user('branch-manager', is_staff=True)
        self.add_permission(self.manager, 'change_pageuser')
        self.add_permission(self.manager, 'delete_pageuser')
        self.add_permission(self.manager, self._get_delete_perm())
        self.add_page_permission(
            self.manager, self.branch, can_change=True, can_change_permissions=True,
            grant_on=ACCESS_PAGE_AND_DESCENDANTS,
        )

    def _get_leaf_user(self, username):
        user = self._get_page_user(username)
        self.add_page_permission(user, self.leaf, can_change=True)
        return user

    def test_user_within_managed_pages_is_subordinate(self):
        target = self._get_leaf_user('leaf-user')
        unassigned = self._get_page_user('unassigned-user', created_by=self.manager)
        group = Group.objects.create(name='leaf group')
        self.add_page_permission(None, self.leaf, group=group, can_change=True)

        subordinates = self._subordinate_user_ids()
        self.assertIn(target.pk, subordinates)
        self.assertIn(unassigned.pk, subordinates)
        self.assertIn(group.pk, self._subordinate_group_ids())

    def test_user_with_global_permission_not_subordinate(self):
        for sites in ([], [self.site1], [self.site2]):
            with self.subTest(sites=sites):
                target = self._get_leaf_user(f'leaf-user-{len(sites)}-{sites[0].pk if sites else 0}')
                self._global_grant(sites, user=target)
                self.assertNotIn(target.pk, self._subordinate_user_ids())

    def test_unassigned_user_with_global_permission_not_subordinate(self):
        target = self._get_page_user('unassigned-user', created_by=self.manager)
        self._global_grant([self.site1], user=target)
        self.assertNotIn(target.pk, self._subordinate_user_ids())

    def test_user_with_page_permission_beyond_managed_pages_not_subordinate(self):
        for page in (self.root, self.other_branch, self.site2_page):
            with self.subTest(page=page.pk):
                target = self._get_leaf_user(f'leaf-user-{page.pk}')
                self.add_page_permission(target, page, can_change=True)
                self.assertNotIn(target.pk, self._subordinate_user_ids())

    def test_user_with_group_permission_beyond_managed_pages_not_subordinate(self):
        global_group = Group.objects.create(name='global group')
        self._global_grant([self.site1], group=global_group)
        page_group = Group.objects.create(name='other branch group')
        self.add_page_permission(None, self.other_branch, group=page_group, can_change=True)
        self.add_page_permission(None, self.leaf, group=page_group, can_change=True)

        for group in (global_group, page_group):
            with self.subTest(group=group.name):
                target = self._get_leaf_user(f'leaf-user-{group.pk}')
                target.groups.add(group)
                self.assertNotIn(target.pk, self._subordinate_user_ids())
                self.assertNotIn(group.pk, self._subordinate_group_ids())

    def test_permission_row_granting_nothing_keeps_holder_subordinate(self):
        target = self._get_leaf_user('leaf-user')
        group = Group.objects.create(name='leaf group')
        self.add_page_permission(None, self.leaf, group=group, can_change=True)
        no_rights = dict.fromkeys(PagePermission.get_all_permissions(), False)

        for page in (self.root, self.other_branch, self.site2_page):
            self.add_page_permission(target, page, **no_rights)
            self.add_page_permission(None, page, group=group, **no_rights)

        self.assertIn(target.pk, self._subordinate_user_ids())
        self.assertIn(group.pk, self._subordinate_group_ids())

    def test_cannot_assign_own_group_with_permission_beyond_managed_pages(self):
        # Being a member of a group does not give the authority to hand its
        # rights beyond the managed pages to another account.
        global_group = Group.objects.create(name='global group')
        self._global_grant([self.site1], group=global_group)
        branch_group = Group.objects.create(name='other branch group')
        self.add_page_permission(None, self.other_branch, group=branch_group, can_change=True)
        site2_group = Group.objects.create(name='site2 group')
        self.add_page_permission(None, self.site2_page, group=site2_group, can_change=True)

        groups = (global_group, branch_group, site2_group)
        self.manager.groups.add(*groups)
        targets = [self._get_leaf_user(f'leaf-user-{group.pk}') for group in groups]

        for group, target in zip(groups, targets, strict=True):
            with self.subTest(group=group.name):
                response = self._assign_groups(target, group)

                self.assertEqual(response.status_code, 200)
                self.assertIn('groups', response.context['adminform'].form.errors)
                self.assertFalse(target.groups.exists())

    def test_can_assign_own_group_within_managed_pages(self):
        plain_group = Group.objects.create(name='no cms permissions')
        leaf_group = Group.objects.create(name='leaf group')
        self.add_page_permission(None, self.leaf, group=leaf_group, can_change=True)
        self.manager.groups.add(plain_group, leaf_group)
        target = self._get_leaf_user('leaf-user')

        response = self._assign_groups(target, plain_group, leaf_group)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(set(target.groups.all()), {plain_group, leaf_group})

    def _manage_branch_page_only(self):
        PagePermission.objects.filter(user=self.manager).update(grant_on=ACCESS_PAGE)

    def _get_branch_holders(self, name, grant_on):
        user = self._get_page_user(f'{name}-user')
        self.add_page_permission(user, self.branch, can_change=True, grant_on=grant_on)
        group = Group.objects.create(name=f'{name} group')
        self.add_page_permission(None, self.branch, group=group, can_change=True, grant_on=grant_on)
        return user, group

    def test_permission_reaching_beyond_managed_scope_not_subordinate(self):
        # The permission is attached to a page the manager manages, but reaches
        # to pages the manager does not.
        self._manage_branch_page_only()

        for grant_on in (ACCESS_PAGE_AND_DESCENDANTS, ACCESS_DESCENDANTS, ACCESS_CHILDREN):
            with self.subTest(grant_on=grant_on):
                user, group = self._get_branch_holders(f'wide-{grant_on}', grant_on)
                self.assertNotIn(user.pk, self._subordinate_user_ids())
                self.assertNotIn(group.pk, self._subordinate_group_ids())

        member = self._get_page_user('member-user')
        self.add_page_permission(member, self.branch, can_change=True, grant_on=ACCESS_PAGE)
        self.assertIn(member.pk, self._subordinate_user_ids())
        member.groups.add(group)
        self.assertNotIn(member.pk, self._subordinate_user_ids())

    def test_permission_within_managed_scope_is_subordinate(self):
        self._manage_branch_page_only()
        user, group = self._get_branch_holders('page-only', ACCESS_PAGE)

        self.assertIn(user.pk, self._subordinate_user_ids())
        self.assertIn(group.pk, self._subordinate_group_ids())

    def test_combined_manager_scopes_cover_permission(self):
        self._manage_branch_page_only()
        user, group = self._get_branch_holders('wide', ACCESS_PAGE_AND_DESCENDANTS)
        self.assertNotIn(user.pk, self._subordinate_user_ids())

        self.add_page_permission(
            self.manager, self.branch, can_change=True, can_change_permissions=True,
            grant_on=ACCESS_DESCENDANTS,
        )

        # Permissions are cached on the user object for the time of a request.
        self.manager = get_user_model().objects.get(pk=self.manager.pk)

        self.assertIn(user.pk, self._subordinate_user_ids())
        self.assertIn(group.pk, self._subordinate_group_ids())

    def test_cannot_take_over_account_reaching_beyond_managed_scope(self):
        self._manage_branch_page_only()
        target, _ = self._get_branch_holders('wide', ACCESS_PAGE_AND_DESCENDANTS)
        data = {'password1': 'taken-over-123', 'password2': 'taken-over-123'}

        with self.login_user_context(self.manager):
            self.assertNotEqual(self.client.post(self._get_password_url(target), data).status_code, 302)

        target = PageUser.objects.get(pk=target.pk)
        self.assertTrue(target.check_password('original-password'))

    def test_cannot_take_over_account_beyond_managed_pages(self):
        target = self._get_leaf_user('leaf-user')
        self._global_grant([self.site1], user=target, can_change_permissions=True)
        data = {'password1': 'taken-over-123', 'password2': 'taken-over-123'}

        with self.login_user_context(self.manager):
            self.assertNotEqual(self.client.get(self.get_admin_url(PageUser, 'change', target.pk)).status_code, 200)
            self.assertNotEqual(self.client.post(self._get_password_url(target), data).status_code, 200)
            self.client.post(self.get_admin_url(PageUser, 'delete', target.pk), {'post': 'yes'})

        target = PageUser.objects.get(pk=target.pk)
        self.assertTrue(target.check_password('original-password'))

    def test_can_still_manage_account_within_managed_pages(self):
        target = self._get_leaf_user('leaf-user')
        data = {'password1': 'changed-by-manager-123', 'password2': 'changed-by-manager-123'}

        with self.login_user_context(self.manager):
            self.assertEqual(self.client.post(self._get_password_url(target), data).status_code, 302)

        target = PageUser.objects.get(pk=target.pk)
        self.assertTrue(target.check_password('changed-by-manager-123'))


@override_settings(CMS_PERMISSION=True)
class UnassignedManagerSubordinatesTest(SubordinatesTestMixin, PermissionsOnTestCase):
    """
    A manager holding no ``can_change_permissions`` right on the site - neither
    global nor on a page - falls back to the accounts and groups they created
    which are not assigned to a page. Once such an account or group holds
    permissions - a global permission, or any permission through a group - it
    is beyond the manager's authority and not subordinate anymore.
    """

    def setUp(self):
        self.site1 = Site.objects.get_current()
        self.page = create_page('page', 'nav_playground.html', 'en', site=self.site1)
        self.manager = self._create_user('unassigned-manager', is_staff=True)

    def _get_created_group(self, name):
        return PageUserGroup.objects.create(name=name, created_by=self.manager)

    def test_created_user_and_group_without_permissions_are_subordinate(self):
        target = self._get_page_user('created-user', created_by=self.manager)
        group = self._get_created_group('created group')

        self.assertIn(target.pk, self._subordinate_user_ids())
        self.assertIn(group.pk, self._subordinate_group_ids())

    def test_created_user_with_global_permission_not_subordinate(self):
        for sites in ([], [self.site1]):
            with self.subTest(sites=sites):
                target = self._get_page_user(f'created-user-{len(sites)}', created_by=self.manager)
                self._global_grant(sites, user=target)
                self.assertNotIn(target.pk, self._subordinate_user_ids())

    def test_created_user_with_group_permission_not_subordinate(self):
        global_group = Group.objects.create(name='global group')
        self._global_grant([self.site1], group=global_group)
        page_group = Group.objects.create(name='page group')
        self.add_page_permission(None, self.page, group=page_group, can_change=True)

        for group in (global_group, page_group):
            with self.subTest(group=group.name):
                target = self._get_page_user(f'created-user-{group.pk}', created_by=self.manager)
                target.groups.add(group)
                self.assertNotIn(target.pk, self._subordinate_user_ids())

    def test_created_group_with_global_permission_not_subordinate(self):
        for sites in ([], [self.site1]):
            with self.subTest(sites=sites):
                group = self._get_created_group(f'created group {len(sites)}')
                self._global_grant(sites, group=group)
                self.assertNotIn(group.pk, self._subordinate_group_ids())
