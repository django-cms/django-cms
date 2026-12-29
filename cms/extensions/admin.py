from urllib.parse import urlencode

from django.contrib import admin
from django.contrib.admin.options import IS_POPUP_VAR, TO_FIELD_VAR, csrf_protect_m
from django.contrib.admin.views.main import ChangeList
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponseRedirect
from django.urls import reverse

from cms.extensions import services as extension_services
from cms.models import Page, PageContent
from cms.pages.permissions import get_page_permissions
from cms.shared.operations import OperationContext
from cms.utils.urlutils import static_with_version


class ExtensionChangeList(ChangeList):
    """Only lists extensions of pages the user may change."""

    def get_queryset(self, request, *args, **kwargs):
        queryset = super().get_queryset(request, *args, **kwargs)
        return self.model_admin.restrict_to_changeable_pages(request, queryset)


class ExtensionAdmin(admin.ModelAdmin):
    page_lookup = "extended_object"
    change_form_template = "admin/cms/extensions/change_form.html"
    add_form_template = "admin/cms/extensions/change_form.html"
    popup_response_template = "admin/cms/extensions/popup_response.html"

    class Media:
        css = {"all": (static_with_version("cms/css/cms.admin.css"),)}

    def can_change_extended_object(self, request, extended):
        return get_page_permissions(request.user).can_change_page(extended)

    def has_page_permission(self, request, obj):
        return self.can_change_extended_object(request, obj.extended_object)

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
        if request.user.is_superuser:
            return queryset
        extensions = queryset.select_related(self.page_lookup).iterator()
        allowed = [obj.pk for obj in extensions if self.has_page_permission(request, obj)]
        return queryset.filter(pk__in=allowed)

    def get_changelist(self, request, **kwargs):
        return ExtensionChangeList

    def save_model(self, request, obj, form, change):
        # The service checks that the user may change what the extension extends.
        extension_services.save_extension(obj, context=OperationContext.from_request(request))

    def delete_model(self, request, obj):
        extension_services.delete_extension(obj, context=OperationContext.from_request(request))

    def delete_queryset(self, request, queryset):
        context = OperationContext.from_request(request)
        with transaction.atomic():
            for extension in queryset:
                extension_services.delete_extension(extension, context=context)


class PageExtensionAdmin(ExtensionAdmin):

    def save_model(self, request, obj, form, change):
        if not change and 'extended_object' in request.GET:
            obj.extended_object = Page.objects.get(pk=request.GET['extended_object'])
        super().save_model(request, obj, form, change)

    def get_model_perms(self, request):
        """
        Return empty perms dict thus hiding the model from admin index.
        """
        return {}

    @csrf_protect_m
    def add_view(self, request, form_url='', extra_context=None):
        """
        Redirect an existing extension to its edit view, or process a stale add POST there.
        """
        extended_object_id = request.GET.get('extended_object', False)
        if extended_object_id:
            try:
                page = Page.objects.get(pk=extended_object_id)
                if not self.can_change_extended_object(request, page):
                    raise PermissionDenied()
                extension = self.model.objects.get(extended_object=page)
                if request.method == 'POST':
                    # Django's change popup response reads the original ID from the URL match.
                    request.resolver_match.kwargs['object_id'] = str(extension.pk)
                    return self.change_view(request, str(extension.pk), form_url, extra_context)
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

    def can_change_extended_object(self, request, extended):
        return get_page_permissions(request.user).can_change_content(extended)

    def save_model(self, request, obj, form, change):
        if not change and 'extended_object' in request.GET:
            obj.extended_object = PageContent.admin_manager.get(pk=request.GET['extended_object'])
        super().save_model(request, obj, form, change)

    def get_model_perms(self, request):
        """
        Return empty perms dict thus hiding the model from admin index.
        """
        return {}

    @csrf_protect_m
    def add_view(self, request, form_url='', extra_context=None):
        """
        Redirect an existing extension to its edit view, or process a stale add POST there.
        """
        extended_object_id = request.GET.get('extended_object', False)
        if extended_object_id:
            try:
                content = PageContent.admin_manager.get(pk=extended_object_id)
                if not self.can_change_extended_object(request, content):
                    raise PermissionDenied()
                extension = self.model.objects.get(extended_object=content)
                if request.method == 'POST':
                    # Django's change popup response reads the original ID from the URL match.
                    request.resolver_match.kwargs['object_id'] = str(extension.pk)
                    return self.change_view(request, str(extension.pk), form_url, extra_context)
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
