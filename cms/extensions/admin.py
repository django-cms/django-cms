from urllib.parse import urlencode

from django.contrib import admin
from django.contrib.admin.options import IS_POPUP_VAR, TO_FIELD_VAR, csrf_protect_m
from django.contrib.admin.views.main import ChangeList
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect
from django.urls import reverse

from cms.models import Page, PageContent
from cms.utils.page_permissions import user_can_change_page
from cms.utils.urlutils import static_with_version


class ExtensionChangeList(ChangeList):
    """Only lists extensions of pages the user may change."""

    def get_queryset(self, request, *args, **kwargs):
        queryset = super().get_queryset(request, *args, **kwargs)
        return self.model_admin.restrict_to_changeable_pages(request, queryset)


class ExtensionAdmin(admin.ModelAdmin):
    change_form_template = "admin/cms/extensions/change_form.html"
    add_form_template = "admin/cms/extensions/change_form.html"
    # Toolbar popups are iframes, so Django's popup response cannot use
    # window.opener. Keep Django's callbacks for regular related-object popups.
    popup_response_template = "admin/cms/extensions/popup_response.html"
    #: Lookup from the extension to the page whose permissions apply.
    page_lookup = "extended_object"

    class Media:
        css = {"all": (static_with_version("cms/css/cms.admin.css"),)}

    def get_page(self, obj):
        """Return the page whose permissions govern the extension ``obj``."""
        extended_object = obj.extended_object
        return extended_object if isinstance(extended_object, Page) else extended_object.page

    def has_page_permission(self, request, obj):
        """An extension is part of its page: it requires the page's change permission."""
        return user_can_change_page(request.user, self.get_page(obj))

    def has_view_permission(self, request, obj=None):
        has_permission = super().has_view_permission(request, obj)
        return has_permission and (obj is None or self.has_page_permission(request, obj))

    def has_change_permission(self, request, obj=None):
        has_permission = super().has_change_permission(request, obj)
        return has_permission and (obj is None or self.has_page_permission(request, obj))

    def has_delete_permission(self, request, obj=None):
        has_permission = super().has_delete_permission(request, obj)
        return has_permission and (obj is None or self.has_page_permission(request, obj))

    def restrict_to_changeable_pages(self, request, queryset):
        """Remove extensions of pages the user is not allowed to change."""
        if request.user.is_superuser:
            return queryset
        pages = Page.objects.filter(pk__in=queryset.order_by().values(self.page_lookup))
        allowed = [page.pk for page in pages if user_can_change_page(request.user, page)]
        return queryset.filter(**{f"{self.page_lookup}__in": allowed})

    def get_changelist(self, request, **kwargs):
        return ExtensionChangeList

    def delete_queryset(self, request, queryset):
        # Bulk deletion (the "delete selected" action) bypasses delete_model().
        if not all(self.has_page_permission(request, obj) for obj in queryset):
            raise PermissionDenied()
        super().delete_queryset(request, queryset)


class PageExtensionAdmin(ExtensionAdmin):

    def save_model(self, request, obj, form, change):
        if not change and 'extended_object' in request.GET:
            obj.extended_object = Page.objects.get(pk=request.GET['extended_object'])
            page = Page.objects.get(pk=request.GET['extended_object'])
        else:
            page = obj.extended_object
        if not user_can_change_page(request.user, page):
            raise PermissionDenied()
        super().save_model(request, obj, form, change)

    def delete_model(self, request, obj):
        if not obj.extended_object.has_change_permission(request.user):
            raise PermissionDenied()
        obj.delete()

    def get_model_perms(self, request):
        """
        Return empty perms dict thus hiding the model from admin index.
        """
        return {}

    @csrf_protect_m
    def add_view(self, request, form_url='', extra_context=None):
        """
        Check if the page already has an extension object. If so, redirect to edit view instead.
        """
        extended_object_id = request.GET.get('extended_object', False)
        if extended_object_id:
            try:
                page = Page.objects.get(pk=extended_object_id)
                if not user_can_change_page(request.user, page):
                    raise PermissionDenied()
                extension = self.model.objects.get(extended_object=page)
                opts = self.model._meta
                change_url = reverse(
                    f'admin:{opts.app_label}_{opts.model_name}_change',
                    args=(extension.pk,),
                    current_app=self.admin_site.name
                )
                # Keep the popup response and CMS iframe context after redirecting.
                popup_context = {
                    key: request.GET[key]
                    for key in (IS_POPUP_VAR, TO_FIELD_VAR, 'cms_path') if key in request.GET
                }
                if popup_context:
                    change_url += '?' + urlencode(popup_context)
                return HttpResponseRedirect(change_url)
            except self.model.DoesNotExist:
                pass
        return super().add_view(request, form_url, extra_context)


class PageContentExtensionAdmin(ExtensionAdmin):
    page_lookup = "extended_object__page"

    def save_model(self, request, obj, form, change):
        if not change and 'extended_object' in request.GET:
            obj.extended_object = PageContent.admin_manager.get(pk=request.GET['extended_object'])
            content = PageContent.admin_manager.get(pk=request.GET['extended_object'])
        else:
            content = obj.extended_object
        if not user_can_change_page(request.user, page=content.page):
            raise PermissionDenied()
        super().save_model(request, obj, form, change)

    def delete_model(self, request, obj):
        page = obj.extended_object.page

        if not user_can_change_page(request.user, page):
            raise PermissionDenied()
        obj.delete()

    def get_model_perms(self, request):
        """
        Return empty perms dict thus hiding the model from admin index.
        """
        return {}

    @csrf_protect_m
    def add_view(self, request, form_url='', extra_context=None):
        """
        Check if the page already has an extension object. If so, redirect to edit view instead.
        """
        extended_object_id = request.GET.get('extended_object', False)
        if extended_object_id:
            try:
                content = PageContent.admin_manager.get(pk=extended_object_id)
                if not user_can_change_page(request.user, content.page):
                    raise PermissionDenied()
                extension = self.model.objects.get(extended_object=content)
                opts = self.model._meta
                change_url = reverse(
                    f'admin:{opts.app_label}_{opts.model_name}_change',
                    args=(extension.pk,),
                    current_app=self.admin_site.name
                )
                # Keep the popup response and CMS iframe context after redirecting.
                popup_context = {
                    key: request.GET[key]
                    for key in (IS_POPUP_VAR, TO_FIELD_VAR, 'cms_path') if key in request.GET
                }
                if popup_context:
                    change_url += '?' + urlencode(popup_context)
                return HttpResponseRedirect(change_url)
            except self.model.DoesNotExist:
                pass
        return super().add_view(request, form_url, extra_context)
