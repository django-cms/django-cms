from copy import deepcopy
from unittest.mock import Mock
from urllib.parse import urlencode

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.sites.models import Site
from django.core.exceptions import PermissionDenied
from django.test.utils import override_settings

from cms.api import create_page, create_page_content
from cms.extensions import PageContentExtension, PageExtension, extension_pool
from cms.extensions.toolbar import ExtensionToolbar
from cms.models import ACCESS_PAGE, EmptyPageContent, Page, PageContent, PagePermission
from cms.test_utils.project.extensionapp.models import (
    MultiTablePageContentExtension,
    MultiTablePageExtension,
    MyPageContentExtension,
    MyPageExtension,
)
from cms.test_utils.testcases import CMSTestCase
from cms.toolbar_pool import toolbar_pool
from cms.utils.urlutils import admin_reverse


class ExtensionsTestCase(CMSTestCase):
    def test_register_extension(self):
        initial_extension_count = len(extension_pool.page_extensions)
        # --- None extension registering -----------------------------
        from cms.exceptions import SubClassNeededError
        none_extension = self.get_none_extension_class()
        self.assertRaises(SubClassNeededError, extension_pool.register, none_extension)
        self.assertEqual(len(extension_pool.page_extensions), initial_extension_count)
        self.assertEqual(len(extension_pool.page_content_extensions), initial_extension_count)

        # --- Page registering ---------------------------------------
        page_extension = self.get_page_extension_class()

        # register first time
        extension_pool.register(page_extension)
        self.assertEqual(len(extension_pool.page_extensions), initial_extension_count + 1)

        # register second time
        extension_pool.register(page_extension)
        self.assertEqual(len(extension_pool.page_extensions), initial_extension_count + 1)

        # --- Page Content registering -------------------------------
        page_content_extension = self.get_page_content_extension_class()

        # register first time
        extension_pool.register(page_content_extension)
        self.assertEqual(len(extension_pool.page_content_extensions), initial_extension_count + 1)

        # register second time
        extension_pool.register(page_content_extension)
        self.assertEqual(len(extension_pool.page_content_extensions), initial_extension_count + 1)

        # --- Unregister ---------------------------------------------
        extension_pool.unregister(page_extension)
        self.assertEqual(len(extension_pool.page_extensions), initial_extension_count)

        extension_pool.unregister(page_content_extension)
        self.assertEqual(len(extension_pool.page_content_extensions), initial_extension_count)

        # Unregister an object that is not registered yet
        extension_pool.unregister(page_extension)
        extension_pool.unregister(page_content_extension)

    def get_page_extension_class(self):
        from django.db import models

        class TestPageExtension(PageExtension):
            content = models.CharField('Content', max_length=50)

            class Meta:
                abstract = True

        return TestPageExtension

    def get_page_content_extension_class(self):
        from django.db import models

        class TestPageContentExtension(PageContentExtension):
            content = models.CharField('Content', max_length=50)

            class Meta:
                abstract = True

        return TestPageContentExtension

    def get_none_extension_class(self):
        class TestNoneExtension:
            pass

        return TestNoneExtension

    def test_copy_extensions(self):
        root = create_page('Root', "nav_playground.html", "en")
        page = create_page('Test Page Extension', "nav_playground.html", "en", parent=root)
        subpage = create_page('Test subpage Extension', "nav_playground.html", "en", parent=page)
        page = Page.objects.get(pk=page.pk)
        page_extension = MyPageExtension(extended_object=page, extra='page extension 1')
        page_extension.save()
        page.mypageextension = page_extension
        page_content = page.get_content_obj()
        page_content_extension = MyPageContentExtension(extended_object=page_content, extra_title='title extension 1')
        page_content_extension.save()
        page.myPageContentExtension = page_content_extension

        subpage_extension = MyPageExtension(extended_object=subpage, extra='page extension 2')
        subpage_extension.save()
        subpage.mypageextension = subpage_extension
        subpage_content = subpage.get_content_obj()
        subpage_content_extension = MyPageContentExtension(
            extended_object=subpage_content,
            extra_title='title extension 2'
        )
        subpage_content_extension.save()
        subpage.myPageContentExtension = subpage_content_extension

        # asserting original extensions
        self.assertEqual(len(extension_pool.get_page_extensions()), 2)
        self.assertEqual(len(extension_pool.get_page_content_extensions()), 2)
        copied_page = page.copy_with_descendants(target_page=None, position='last-child', user=self.get_superuser())

        # asserting original + copied extensions
        self.assertEqual(len(extension_pool.get_page_extensions()), 4)
        self.assertEqual(len(extension_pool.get_page_content_extensions()), 4)

        # testing extension content
        old_page_extensions = [page_extension, subpage_extension]
        old_title_extension = [page_content_extension, subpage_content_extension]
        for index, new_page in enumerate([copied_page] + list(copied_page.get_descendant_pages())):
            self.assertEqual(
                extension_pool.get_page_extensions(new_page)[0].extra,
                old_page_extensions[index].extra
            )
            self.assertEqual(
                extension_pool.get_page_content_extensions(
                    new_page.pagecontent_set.get(language='en')
                )[0].extra_title,
                old_title_extension[index].extra_title
            )
            # check that objects are actually different
            self.assertNotEqual(
                extension_pool.get_page_extensions(new_page)[0].pk,
                old_page_extensions[index].pk
            )
            self.assertNotEqual(
                extension_pool.get_page_content_extensions(new_page.pagecontent_set.get(language='en'))[0].pk,
                old_title_extension[index].pk
            )

        # Test deleting original page for #3987
        page.delete()
        # asserting original extensions are gone, but copied ones should still exist
        self.assertEqual(len(extension_pool.get_page_extensions()), 2)
        self.assertEqual(len(extension_pool.get_page_content_extensions()), 2)

    def test_copy_multitable_extensions(self):
        root = create_page('Root', "nav_playground.html", "en")
        page = create_page('Test Multi-Table Page Extension', "nav_playground.html", "en", parent=root)
        subpage = create_page('Test Multi-Table subpage Extension', "nav_playground.html", "en", parent=page)
        page = Page.objects.get(pk=page.pk)
        page_extension = MultiTablePageExtension(
            extended_object=page,
            extension_parent_field='page extension 1',
            multitable_extra='multi-table page extension 1'
        )
        page_extension.save()
        page.multitablepageextension = page_extension
        title = page.get_content_obj()
        title_extension = MultiTablePageContentExtension(
            extended_object=title,
            extension_content_parent_field='content extension 1',
            multitable_extra_content='multi-table content extension 1'
        )
        title_extension.save()
        page.multitablepagecontentextension = title_extension

        subpage_extension = MultiTablePageExtension(
            extended_object=subpage,
            extension_parent_field='page extension 2',
            multitable_extra='multi-table page extension 2'
        )
        subpage_extension.save()
        subpage.multitablepageextension = subpage_extension
        subtitle = subpage.get_content_obj()
        subtitle_extension = MultiTablePageContentExtension(
            extended_object=subtitle,
            extension_content_parent_field='title extension 2',
            multitable_extra_content='multi-table title extension 2'
        )
        subtitle_extension.save()
        subpage.multitablepagecontentextension = subtitle_extension

        # asserting original extensions
        self.assertEqual(len(extension_pool.get_page_extensions()), 2)
        self.assertEqual(len(extension_pool.get_page_content_extensions()), 2)

        copied_page = page.copy_with_descendants(target_page=None, position='last-child', user=self.get_superuser())

        # asserting original + copied extensions
        self.assertEqual(len(extension_pool.get_page_extensions()), 4)
        self.assertEqual(len(extension_pool.get_page_content_extensions()), 4)

        # testing extension content
        old_page_extensions = [page_extension, subpage_extension]
        old_title_extension = [title_extension, subtitle_extension]
        for index, new_page in enumerate([copied_page] + list(copied_page.get_descendant_pages())):
            copied_page_extension = extension_pool.get_page_extensions(new_page)[0]
            copied_title_extension = extension_pool.get_page_content_extensions(
                new_page.pagecontent_set.get(language='en')
            )[0]
            self.assertEqual(
                copied_page_extension.extension_parent_field,
                old_page_extensions[index].extension_parent_field
            )
            self.assertEqual(
                copied_page_extension.multitable_extra,
                old_page_extensions[index].multitable_extra
            )
            self.assertEqual(
                copied_title_extension.extension_content_parent_field,
                old_title_extension[index].extension_content_parent_field
            )
            self.assertEqual(
                copied_title_extension.multitable_extra_content,
                old_title_extension[index].multitable_extra_content
            )
            # check that objects are actually different
            self.assertNotEqual(
                extension_pool.get_page_extensions(new_page)[0].pk,
                old_page_extensions[index].pk
            )
            self.assertNotEqual(
                extension_pool.get_page_content_extensions(new_page.pagecontent_set.get(language='en'))[0].pk,
                old_title_extension[index].pk
            )

        # Test deleting original page for #3987
        page.delete()
        # asserting original extensions are gone, but copied ones should still exist
        self.assertEqual(len(extension_pool.get_page_extensions()), 2)
        self.assertEqual(len(extension_pool.get_page_content_extensions()), 2)


class ExtensionAdminTestCase(CMSTestCase):

    def setUp(self):
        User = get_user_model()

        self.admin = self.get_superuser()
        self.normal_guy = self.get_staff_user_with_std_permissions()

        if get_user_model().USERNAME_FIELD == 'email':
            self.no_page_permission_user = User.objects.create_user(
                'no_page_permission', 'test2@test.com', 'test2@test.com'
            )
        else:
            self.no_page_permission_user = User.objects.create_user(
                'no_page_permission', 'test2@test.com', 'no_page_permission'
            )

        self.no_page_permission_user.is_staff = True
        self.no_page_permission_user.is_active = True
        self.no_page_permission_user.save()
        [self.no_page_permission_user.user_permissions.add(p) for p in Permission.objects.filter(
            codename__in=[
                'change_mypageextension', 'change_myPageContentExtension',
                'add_mypageextension', 'add_myPageContentExtension',
                'delete_mypageextension', 'delete_myPageContentExtension',
            ]
        )]
        self.site = Site.objects.get(pk=1)
        self.page = create_page(
            'My Extension Page', 'nav_playground.html', 'en',
            site=self.site, created_by=self.admin)
        self.page_title = self.page.get_content_obj('en')
        create_page_content('de', 'de title', self.page)
        self.page_extension = MyPageExtension.objects.create(
            extended_object=self.page,
            extra="page extension text")
        self.title_extension = MyPageContentExtension.objects.create(
            extended_object=self.page.get_content_obj(),
            extra_title="title extension text")

        self.page_without_extension = create_page(
            'A Page', 'nav_playground.html', 'en',
            site=self.site, created_by=self.admin)
        self.page_title_without_extension = self.page_without_extension.get_content_obj()

    def test_page_content_extension_without_translation(self):
        request = self.get_request(language='fr', page=self.page)
        toolbar = ExtensionToolbar(request, Mock(get_object=Mock(return_value=None)), False, '')
        toolbar.model = MyPageContentExtension
        with self.assertNumQueries(0):
            # Exercise both absent content and the missing-translation sentinel.
            for content in (None, EmptyPageContent(language='fr', page=self.page)):
                with self.subTest(content=content):
                    toolbar.page = self.page
                    toolbar.page_content = content
                    self.assertEqual(toolbar.get_page_content_extension_admin(), (None, None))

    def test_explicit_missing_translation_does_not_use_toolbar_content(self):
        request = self.get_request(language='en', page=self.page)
        toolbar = ExtensionToolbar(request, Mock(get_object=Mock(return_value=self.page_title)), False, '')
        toolbar.model = MyPageContentExtension
        missing_content = EmptyPageContent(language='fr', page=self.page)
        with self.assertNumQueries(0):
            self.assertEqual(toolbar.get_page_content_extension_admin(missing_content), (None, None))
        self.assertEqual(
            toolbar.get_page_content_extension_admin(),
            (
                self.title_extension,
                admin_reverse('extensionapp_mypagecontentextension_change', args=(self.title_extension.pk,)),
            ),
        )

    def test_existing_extension_redirect_preserves_popup_context(self):
        cases = (
            ('mypageextension', self.page, self.page_extension),
            ('mypagecontentextension', self.page_title, self.title_extension),
        )
        with self.login_user_context(self.admin):
            for model_name, extended_object, extension in cases:
                for popup in (False, True):
                    with self.subTest(model=model_name, popup=popup):
                        query = {'extended_object': extended_object.pk}
                        context = {'_popup': '1', 'cms_path': '/en/?edit&language=en', '_to_field': 'id'} if popup else {}
                        query.update(context)
                        url = admin_reverse(f'extensionapp_{model_name}_add') + '?' + urlencode(query)
                        expected = admin_reverse(f'extensionapp_{model_name}_change', args=(extension.pk,))
                        if context:
                            expected += '?' + urlencode(context)
                        response = self.client.get(url)
                        self.assertRedirects(response, expected, fetch_redirect_response=False)

    def test_existing_extension_add_submission_updates_extension(self):
        """A stale add form must save its POST after another editor creates the extension."""
        cases = (
            (self.page_extension, 'extra'),
            (self.title_extension, 'extra_title'),
        )
        with self.login_user_context(self.admin):
            for extension, field in cases:
                with self.subTest(model=type(extension)):
                    model = type(extension)
                    count = model.objects.count()
                    opts = model._meta
                    url = admin_reverse(f'{opts.app_label}_{opts.model_name}_add') + '?' + urlencode({
                        'extended_object': extension.extended_object_id,
                        '_popup': '1',
                        'cms_path': '/en/?edit',
                    })
                    response = self.client.post(url, {field: 'second editor', '_save': '1', '_popup': '1'})
                    self.assertContains(response, 'class="cms-close-frame"')
                    self.assertNotContains(response, 'admin/js/popup_response.js')
                    extension.refresh_from_db()
                    self.assertEqual(getattr(extension, field), 'second editor')
                    self.assertEqual(model.objects.count(), count)

                    # Invalid submissions stay in the form and preserve the saved value.
                    response = self.client.post(url, {field: 'x' * 256, '_save': '1', '_popup': '1'})
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.context['adminform'].form.errors)
                    self.assertNotContains(response, 'class="cms-close-frame"')
                    extension.refresh_from_db()
                    self.assertEqual(getattr(extension, field), 'second editor')

        with self.login_user_context(self.no_page_permission_user):
            for extension, field in cases:
                with self.subTest(model=type(extension), permission=False):
                    opts = extension._meta
                    url = admin_reverse(f'{opts.app_label}_{opts.model_name}_add') + '?' + urlencode({
                        'extended_object': extension.extended_object_id,
                        '_popup': '1',
                        'cms_path': '/en/?edit',
                    })
                    response = self.client.post(url, {field: 'unauthorized', '_popup': '1'})
                    self.assertEqual(response.status_code, 403)
                    extension.refresh_from_db()
                    self.assertEqual(getattr(extension, field), 'second editor')

    def test_extension_popup_responses(self):
        """CMS iframe saves close without executing Django's window.opener callbacks."""
        cases = (
            (MyPageExtension, self.page_without_extension, 'extra'),
            (MyPageContentExtension, self.page_title_without_extension, 'extra_title'),
        )
        with self.login_user_context(self.admin):
            for model, extended_object, field in cases:
                for cms_modal in (True, False):
                    query = '?_popup=1'
                    if cms_modal:
                        query += '&cms_path=/'
                    opts = model._meta
                    prefix = f'{opts.app_label}_{opts.model_name}'
                    for action in ('add', 'change', 'delete'):
                        with self.subTest(model=model, cms_modal=cms_modal, action=action):
                            if action == 'add':
                                url = admin_reverse(f'{prefix}_add')
                                url += query + f'&extended_object={extended_object.pk}'
                                data = {field: 'created', '_popup': '1'}
                            else:
                                extension = model.objects.get(extended_object=extended_object)
                                url = admin_reverse(f'{prefix}_{action}', args=(extension.pk,)) + query
                                data = {'post': 'yes', '_popup': '1'} if action == 'delete' else {
                                    field: 'updated', '_popup': '1',
                                }
                            response = self.client.post(url, data)
                            self.assertEqual(response.status_code, 200)
                            if cms_modal:
                                self.assertContains(response, 'class="cms-close-frame"')
                                self.assertContains(response, 'class="success"')
                                self.assertNotContains(response, 'admin/js/popup_response.js')
                            else:
                                self.assertContains(response, 'admin/js/popup_response.js')
                                self.assertNotContains(response, 'cms-close-frame')
                            if action == 'delete':
                                self.assertFalse(model.objects.filter(extended_object=extended_object).exists())
                            else:
                                extension = model.objects.get(extended_object=extended_object)
                                self.assertEqual(getattr(extension, field), data[field])

    def test_duplicate_extensions(self):
        with self.login_user_context(self.admin):
            content = self.get_pagecontent_obj(self.page, 'en')
            # create page copy
            page_data = {
                'title': 'type1', 'slug': 'type1', '_save': 1, 'template': 'nav_playground.html',
                'site': 1, 'language': 'en', 'source': self.page.pk,
            }
            self.assertEqual(Page.objects.all().count(), 2)
            self.assertEqual(MyPageExtension.objects.all().count(), 1)
            self.assertEqual(MyPageContentExtension.objects.all().count(), 1)
            response = self.client.post(
                self.get_admin_url(PageContent, 'duplicate', content.pk),
                data=page_data,
            )
            # Check that page and its extensions have been copied
            self.assertRedirects(response, self.get_pages_admin_list_uri('en'))
            self.assertEqual(Page.objects.all().count(), 3)
            self.assertEqual(MyPageExtension.objects.all().count(), 2)
            self.assertEqual(MyPageContentExtension.objects.all().count(), 2)

    def test_admin_page_extension(self):
        with self.login_user_context(self.admin):
            # add a new extension
            response = self.client.get(
                admin_reverse(
                    'extensionapp_mypageextension_add'
                ) + '?extended_object=%s' % self.page_without_extension.pk
            )
            self.assertEqual(response.status_code, 200)
            # make sure there is no extension yet
            self.assertFalse(MyPageExtension.objects.filter(extended_object=self.page_without_extension).exists())
            post_data = {
                'extra': 'my extra'
            }
            response = self.client.post(
                admin_reverse(
                    'extensionapp_mypageextension_add'
                ) + '?extended_object=%s' % self.page_without_extension.pk,
                post_data, follow=True
            )
            created_page_extension = MyPageExtension.objects.get(extended_object=self.page_without_extension)

            # can delete extension
            response = self.client.post(
                admin_reverse('extensionapp_mypageextension_delete', args=(created_page_extension.pk,)),
                {'post': 'yes'}, follow=True
            )
            self.assertFalse(MyPageExtension.objects.filter(extended_object=self.page_without_extension).exists())

            # accessing the add view on a page that already has an extension should redirect
            response = self.client.get(
                admin_reverse('extensionapp_mypageextension_add') + '?extended_object=%s' % self.page.pk
            )
            self.assertRedirects(
                response, admin_reverse('extensionapp_mypageextension_change', args=(self.page_extension.pk,))
            )

            # saving an extension should work without the GET parameter
            post_data = {
                'extra': 'my extra text'
            }
            self.client.post(
                admin_reverse('extensionapp_mypageextension_change', args=(self.page_extension.pk,)),
                post_data, follow=True
            )
            self.assertTrue(MyPageExtension.objects.filter(extra='my extra text', pk=self.page_extension.pk).exists())

        with self.login_user_context(self.no_page_permission_user):
            # can't save if user does not have permissions to change the page
            post_data = {
                'extra': 'try to change extra text'
            }
            response = self.client.post(
                admin_reverse('extensionapp_mypageextension_change', args=(self.page_extension.pk,)),
                post_data, follow=True
            )
            self.assertEqual(response.status_code, 403)

            # can't delete without page permission
            response = self.client.post(
                admin_reverse('extensionapp_mypageextension_delete', args=(self.page_extension.pk,)),
                {'post': 'yes'}, follow=True
            )
            self.assertEqual(response.status_code, 403)
            self.assertTrue(MyPageExtension.objects.filter(extended_object=self.page).exists())

    def test_toolbar_page_extension(self):
        old_toolbars = deepcopy(toolbar_pool.toolbars)

        class SampleExtension(ExtensionToolbar):
            model = MyPageExtension  # The PageExtension / TitleExtension you are working with

            def populate(self):
                current_page_menu = self._setup_extension_toolbar()
                if current_page_menu:
                    position = 0
                    page_extension, url = self.get_page_extension_admin()
                    if url:
                        current_page_menu.add_modal_item(
                            'TestItem',
                            url=url,
                            disabled=not self.toolbar.edit_mode_active,
                            position=position
                        )
        toolbar_pool.register(SampleExtension)
        with self.login_user_context(self.admin):
            response = self.client.get(f'{self.page.get_absolute_url()}?edit')
            self.assertIn("TestItem", response.rendered_content)
        toolbar_pool.toolbars = old_toolbars

    def test_toolbar_page_content_extension(self):
        old_toolbars = deepcopy(toolbar_pool.toolbars)

        class SampleExtension(ExtensionToolbar):
            model = MyPageContentExtension

            def populate(self):
                current_page_menu = self._setup_extension_toolbar()
                if current_page_menu:
                    position = 0
                    pagecontent_extension, url = self.get_page_content_extension_admin()
                    current_page_menu.add_modal_item(
                        'TestItem',
                        url=url,
                        disabled=not self.toolbar.edit_mode_active,
                        position=position
                    )
        toolbar_pool.register(SampleExtension)
        with self.login_user_context(self.admin):
            response = self.client.get(f'{self.page.get_absolute_url()}?edit')
            self.assertIn("TestItem", response.rendered_content)
        toolbar_pool.toolbars = old_toolbars

    def test_admin_title_extension(self):
        with self.login_user_context(self.admin):
            # add a new extension
            response = self.client.get(
                admin_reverse(
                    'extensionapp_mypagecontentextension_add'
                ) + '?extended_object=%s' % self.page_title_without_extension.pk
            )
            self.assertEqual(response.status_code, 200)
            # make sure there is no extension yet
            self.assertFalse(
                MyPageContentExtension.objects.filter(extended_object=self.page_title_without_extension).exists()
            )
            post_data = {
                'extra_title': 'my extra title'
            }
            self.client.post(
                admin_reverse(
                    'extensionapp_mypagecontentextension_add'
                ) + '?extended_object=%s' % self.page_title_without_extension.pk,
                post_data, follow=True
            )
            created_title_extension = MyPageContentExtension.objects.get(
                extended_object=self.page_title_without_extension
            )

            # can delete extension
            self.client.post(
                admin_reverse('extensionapp_mypagecontentextension_delete', args=(created_title_extension.pk,)),
                {'post': 'yes'}, follow=True
            )
            self.assertFalse(
                MyPageContentExtension.objects.filter(extended_object=self.page_title_without_extension).exists()
            )

            # accessing the add view on a page that already has an extension should redirect
            response = self.client.get(
                admin_reverse('extensionapp_mypagecontentextension_add') + '?extended_object=%s' % self.page_title.pk
            )
            self.assertRedirects(
                response, admin_reverse('extensionapp_mypagecontentextension_change', args=(self.title_extension.pk,))
            )

            # saving an extension should work without the GET parameter
            post_data = {
                'extra_title': 'my extra text'
            }
            self.client.post(
                admin_reverse('extensionapp_mypagecontentextension_change', args=(self.title_extension.pk,)),
                post_data, follow=True
            )
            self.assertTrue(
                MyPageContentExtension.objects.filter(extra_title='my extra text', pk=self.title_extension.pk).exists()
            )

        with self.login_user_context(self.no_page_permission_user):
            # can't save if user does not have permissions to change the page
            post_data = {
                'extra_title': 'try to change extra text'
            }
            response = self.client.post(
                admin_reverse('extensionapp_mypagecontentextension_change', args=(self.title_extension.pk,)),
                post_data, follow=True
            )
            self.assertEqual(response.status_code, 403)

            # can't delete without page permission
            response = self.client.post(
                admin_reverse('extensionapp_mypagecontentextension_delete', args=(self.title_extension.pk,)),
                {'post': 'yes'}, follow=True
            )
            self.assertEqual(response.status_code, 403)
            self.assertTrue(MyPageContentExtension.objects.filter(extended_object=self.page_title).exists())


@override_settings(CMS_PERMISSION=True)
class ExtensionAdminPagePermissionTestCase(CMSTestCase):
    """Extension admins must apply the permissions of the extended page to every view."""

    def setUp(self):
        self.editor = self._create_user("editor", is_staff=True)
        self.editor.user_permissions.add(*Permission.objects.filter(codename__in=[
            'change_page',
            'add_mypageextension', 'change_mypageextension', 'delete_mypageextension',
            'add_mypagecontentextension', 'change_mypagecontentextension', 'delete_mypagecontentextension',
        ]))
        admin = self.get_superuser()
        self.own_page = create_page('Mine', 'nav_playground.html', 'en', created_by=admin)
        self.other_page = create_page('Secret', 'nav_playground.html', 'en', created_by=admin)
        PagePermission.objects.create(user=self.editor, page=self.own_page, can_change=True, grant_on=ACCESS_PAGE)
        self.cases = []
        for model, name, field, get_target in (
            (MyPageExtension, 'mypageextension', 'extra', lambda page: page),
            (MyPageContentExtension, 'mypagecontentextension', 'extra_title', lambda page: page.get_content_obj('en')),
        ):
            own = model.objects.create(extended_object=get_target(self.own_page), **{field: 'own text'})
            other = model.objects.create(extended_object=get_target(self.other_page), **{field: 'TOPSECRET'})
            self.cases.append((model, name, own, other))

    def test_change_view_requires_page_permission(self):
        with self.login_user_context(self.editor):
            for _model, name, own, other in self.cases:
                with self.subTest(model=name):
                    response = self.client.get(admin_reverse(f'extensionapp_{name}_change', args=(own.pk,)))
                    self.assertContains(response, 'own text')
                    response = self.client.get(admin_reverse(f'extensionapp_{name}_change', args=(other.pk,)))
                    self.assertEqual(response.status_code, 403)

    def test_add_view_does_not_reveal_extension_of_foreign_page(self):
        with self.login_user_context(self.editor):
            for _model, name, own, other in self.cases:
                with self.subTest(model=name):
                    url = admin_reverse(f'extensionapp_{name}_add') + '?extended_object=%s'
                    response = self.client.get(url % own.extended_object.pk)
                    self.assertRedirects(
                        response, admin_reverse(f'extensionapp_{name}_change', args=(own.pk,)),
                        fetch_redirect_response=False,
                    )
                    response = self.client.get(url % other.extended_object.pk)
                    self.assertEqual(response.status_code, 403)

    def test_changelist_only_lists_extensions_of_changeable_pages(self):
        with self.login_user_context(self.editor):
            for _model, name, own, other in self.cases:
                with self.subTest(model=name):
                    response = self.client.get(admin_reverse(f'extensionapp_{name}_changelist'))
                    self.assertEqual(list(response.context['cl'].result_list), [own])
        with self.login_user_context(self.get_superuser()):
            for _model, name, own, other in self.cases:
                with self.subTest(model=name, user='superuser'):
                    response = self.client.get(admin_reverse(f'extensionapp_{name}_changelist'))
                    self.assertCountEqual(response.context['cl'].result_list, [own, other])

    def test_bulk_delete_requires_page_permission(self):
        with self.login_user_context(self.editor):
            for model, name, own, other in self.cases:
                with self.subTest(model=name):
                    self.client.post(
                        admin_reverse(f'extensionapp_{name}_changelist'),
                        {'action': 'delete_selected', '_selected_action': [own.pk, other.pk], 'post': 'yes'},
                    )
                    self.assertTrue(model.objects.filter(pk=other.pk).exists())
                    self.assertFalse(model.objects.filter(pk=own.pk).exists())

    def test_delete_queryset_requires_page_permission(self):
        request = self.get_request()
        request.user = self.editor
        for model, name, _own, other in self.cases:
            with self.subTest(model=name):
                model_admin = admin.site._registry[model]
                with self.assertRaises(PermissionDenied):
                    model_admin.delete_queryset(request, model.objects.all())
                self.assertTrue(model.objects.filter(pk=other.pk).exists())


@override_settings(CMS_PERMISSION=False)
class ExtensionAdminWithoutCMSPermissionTestCase(CMSTestCase):
    """Without CMS_PERMISSION the extension admins require the ``change_page`` model permission."""

    extension_permissions = [
        'add_mypageextension', 'change_mypageextension', 'delete_mypageextension',
        'add_mypagecontentextension', 'change_mypagecontentextension', 'delete_mypagecontentextension',
    ]

    def setUp(self):
        self.page = create_page('A Page', 'nav_playground.html', 'en', created_by=self.get_superuser())
        self.cases = [
            (
                'mypageextension',
                MyPageExtension.objects.create(extended_object=self.page, extra='TOPSECRET'),
            ),
            (
                'mypagecontentextension',
                MyPageContentExtension.objects.create(
                    extended_object=self.page.get_content_obj('en'), extra_title='TOPSECRET'
                ),
            ),
        ]

    def _get_user(self, username, *extra_permissions):
        user = self._create_user(username, is_staff=True)
        user.user_permissions.add(*Permission.objects.filter(
            codename__in=[*self.extension_permissions, *extra_permissions]
        ))
        return user

    def _bulk_delete(self, name, extension):
        return self.client.post(
            admin_reverse(f'extensionapp_{name}_changelist'),
            {'action': 'delete_selected', '_selected_action': [extension.pk], 'post': 'yes'},
        )

    def test_user_without_change_page_permission(self):
        user = self._get_user('no_change_page')
        request = self.get_request()
        request.user = user
        with self.login_user_context(user):
            for name, extension in self.cases:
                model = type(extension)
                with self.subTest(model=name):
                    response = self.client.get(admin_reverse(f'extensionapp_{name}_change', args=(extension.pk,)))
                    self.assertEqual(response.status_code, 403)

                    response = self.client.get(
                        admin_reverse(f'extensionapp_{name}_add') + f'?extended_object={extension.extended_object.pk}'
                    )
                    self.assertEqual(response.status_code, 403)

                    response = self.client.get(admin_reverse(f'extensionapp_{name}_changelist'))
                    self.assertEqual(list(response.context['cl'].result_list), [])

                    self._bulk_delete(name, extension)
                    self.assertTrue(model.objects.filter(pk=extension.pk).exists())

                    with self.assertRaises(PermissionDenied):
                        admin.site._registry[model].delete_queryset(request, model.objects.all())
                    self.assertTrue(model.objects.filter(pk=extension.pk).exists())

    def test_user_with_change_page_permission(self):
        with self.login_user_context(self._get_user('change_page', 'change_page')):
            for name, extension in self.cases:
                model = type(extension)
                with self.subTest(model=name):
                    response = self.client.get(admin_reverse(f'extensionapp_{name}_change', args=(extension.pk,)))
                    self.assertContains(response, 'TOPSECRET')

                    response = self.client.get(admin_reverse(f'extensionapp_{name}_changelist'))
                    self.assertEqual(list(response.context['cl'].result_list), [extension])

                    self._bulk_delete(name, extension)
                    self.assertFalse(model.objects.filter(pk=extension.pk).exists())
