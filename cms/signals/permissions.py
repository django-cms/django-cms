from django.contrib.auth import get_user_model
from django.db import transaction

from cms.cache import invalidate_cms_page_cache
from cms.cache.permissions import clear_user_permission_cache
from cms.models import PageUser, PageUserGroup
from menus.menu_pool import menu_pool

User = get_user_model()

#: Signals sent while a fixture is being loaded carry ``raw=True``. Related objects
#: are not guaranteed to exist yet at that point, so receivers must not touch the
#: database or the caches. See
#: https://docs.djangoproject.com/en/stable/topics/db/fixtures/#how-fixtures-are-saved-to-the-database


def post_save_user(instance, raw, created, **kwargs):
    """Signal called when new user is created, required only when CMS_PERMISSION.
    Assigns creator of the user to PageUserInfo model, so we know who had created
    this user account.

    Flushes permission cache for the user.

    requires: CurrentUserMiddleware
    """
    if raw:
        return

    from cms.utils.permissions import get_current_user

    # read current user from thread locals
    creator = get_current_user()
    if not creator or not created or creator.is_anonymous:
        return

    # Only insert the PageUser row: a regular save would write the user row
    # again and re-run the user's save signals.
    PageUser(user_ptr_id=instance.pk, created_by=creator).save_base(raw=True, force_insert=True)

    clear_user_permission_cache(instance)
    menu_pool.clear(all=True)


def post_save_user_group(instance, raw, created, **kwargs):
    """The same like post_save_user, but for Group, required only when
    CMS_PERMISSION.
    Assigns creator of the group to PageUserGroupInfo model, so we know who had
    created this user account.

    requires: CurrentUserMiddleware
    """
    if raw:
        return

    from cms.utils.permissions import get_current_user

    # read current user from thread locals
    creator = get_current_user()
    if not creator or not created or creator.is_anonymous:
        return
    # Only insert the PageUserGroup row, see post_save_user.
    PageUserGroup(group_ptr_id=instance.pk, created_by=creator).save_base(raw=True, force_insert=True)


#: User fields that neither grant permissions nor appear in menus. Django saves
#: ``last_login`` alone on every login, which must not flush the caches.
PERMISSION_IRRELEVANT_USER_FIELDS = frozenset({"last_login"})


def pre_save_user(instance, raw, update_fields=None, **kwargs):
    if raw:
        return
    if update_fields and PERMISSION_IRRELEVANT_USER_FIELDS.issuperset(update_fields):
        return
    clear_user_permission_cache(instance)
    menu_pool.clear(all=True)


def pre_delete_user(instance, **kwargs):
    clear_user_permission_cache(instance)
    menu_pool.clear(all=True)


def pre_save_group(instance, raw, **kwargs):
    if raw:
        return
    if instance.pk:
        menu_pool.clear(all=True)
        user_set = instance.user_set
        for user in user_set.all():
            clear_user_permission_cache(user)


def pre_delete_group(instance, **kwargs):
    user_set = instance.user_set
    menu_pool.clear(all=True)
    for user in user_set.all():
        clear_user_permission_cache(user)


def user_m2m_changed(instance, action, reverse, pk_set, raw=False, **kwargs):
    # Django >= 6.1 forwards ``raw`` to m2m_changed; older versions never send it.
    if raw:
        return
    if action in (
        "pre_add",
        "pre_remove",
    ):
        menu_pool.clear(all=True)
        if reverse:
            for user in User.objects.filter(pk__in=pk_set):
                clear_user_permission_cache(user)
        else:
            clear_user_permission_cache(instance)


def _clear_users_permissions(instance):
    if instance.user:
        clear_user_permission_cache(instance.user)
        menu_pool.clear(all=True)
    if instance.group:
        user_set = instance.group.user_set
        for user in user_set.all():
            clear_user_permission_cache(user)
        menu_pool.clear(all=True)


def _invalidate_page_cache_for_view_restriction(instance, using=None):
    """A view restriction takes pages away from anonymous visitors, but the page
    cache is consulted before any permission check and still holds the responses
    rendered while those pages were public. Drop them -- the restriction may cover
    a whole subtree, so the page cache is invalidated as a whole.

    Rows without ``can_view`` do not affect what anonymous visitors may see, and
    lifting a restriction leaves nothing stale behind (restricted pages are never
    served from the page cache), so neither invalidates the cache.
    """
    if instance.can_view:
        invalidate_cms_page_cache()
        # The row is not visible to other connections before the transaction
        # commits: a concurrent anonymous request would cache the page again.
        # The callback has to wait for the database the row is written to.
        transaction.on_commit(invalidate_cms_page_cache, using=using)


def pre_save_pagepermission(instance, raw, **kwargs):
    if raw:
        return
    _clear_users_permissions(instance)


def post_save_pagepermission(instance, raw, using=None, **kwargs):
    """Runs once the row is written: without a transaction ``on_commit`` calls
    back at once, and before the save an anonymous request could still cache
    the public page after the invalidation."""
    if raw:
        return
    _invalidate_page_cache_for_view_restriction(instance, using=using)


def pre_delete_pagepermission(instance, **kwargs):
    _clear_users_permissions(instance)


def pre_save_globalpagepermission(instance, raw, **kwargs):
    if raw:
        return
    _clear_users_permissions(instance)


def pre_delete_globalpagepermission(instance, **kwargs):
    _clear_users_permissions(instance)
