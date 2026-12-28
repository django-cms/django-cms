from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache, wraps

from django.contrib.auth import get_permission_codename, get_user_model
from django.contrib.auth.models import Group
from django.contrib.sites.models import Site
from django.db.models import Q

from cms.constants import ROOT_USER_LEVEL, SCRIPT_USERNAME
from cms.exceptions import NoPermissionsException
from cms.models import GlobalPagePermission, PagePermission, PermissionTupleList
from cms.utils.compat.dj import available_attrs
from cms.utils.conf import get_cms_setting
from cms.utils.page import get_clean_username


class _CurrentUserRef:
    """Identity-comparable holder for the value of :data:`_current_user`.

    ``request.user`` is a ``SimpleLazyObject``, and asgiref compares context
    variables when it restores a context after handing control back to the
    event loop (``asgiref.sync._restore_context``). Comparing a lazy user
    evaluates it, which runs the auth backend's database query on the event
    loop thread and raises ``SynchronousOnlyOperation`` -- in some asgiref
    versions before the result future is completed, hanging the request.

    Storing the user behind this wrapper keeps the context variable cheap to
    compare (default identity equality) so the user is only evaluated where
    django CMS actually reads it, in synchronous code.
    """

    __slots__ = ('user',)

    def __init__(self, user):
        self.user = user


# context variable support for async-safe user tracking
_current_user: ContextVar = ContextVar('current_user', default=None)


def set_current_user(user):
    """
    Assigns current user from request to context variable, used by
    CurrentUserMiddleware.

    Returns the ``contextvars.Token`` for the change, so callers can restore
    the previous value with :func:`reset_current_user`.
    """
    return _current_user.set(_CurrentUserRef(user) if user is not None else None)


def reset_current_user(token):
    """
    Restores the current user context variable to the value it held before the
    ``set_current_user`` call that produced ``token``.
    """
    _current_user.reset(token)


def get_current_user():
    """
    Returns current user, or None
    """
    ref = _current_user.get()
    return ref.user if ref is not None else None


def get_current_user_name():
    current_user = get_current_user()

    if not current_user:
        return SCRIPT_USERNAME
    return get_clean_username(current_user)


@contextmanager
def current_user(user):
    """
    Changes the current user just within a context.
    """
    old_user = get_current_user()
    set_current_user(user)
    yield
    set_current_user(old_user)


def get_model_permission_codename(model, action):
    opts = model._meta
    return opts.app_label + '.' + get_permission_codename(action, opts)


def user_can_view_placeholder_source(user, source):
    """Whether ``user`` may view the placeholders attached to ``source``.

    Viewing the (read-only) structure board of a frontend-editable object
    requires only *view* permission; mutating its plugins stays gated by
    change permission at the plugin endpoints. This lets headless reviewers
    inspect content structure without edit rights.

    Honours a custom ``has_placeholder_view_permission`` hook on the object
    and otherwise grants access to users holding the model/object ``view`` or
    ``change`` permission (change implies the right to view).
    """
    if hasattr(source, "has_placeholder_view_permission"):
        return source.has_placeholder_view_permission(user)
    model = type(source)
    perms = (
        get_model_permission_codename(model, "view"),
        get_model_permission_codename(model, "change"),
    )
    return any(user.has_perm(perm) or user.has_perm(perm, source) for perm in perms)


def _has_global_permission(user, site, action):
    if not user.is_authenticated:
        return False

    if user.is_superuser:
        return True

    codename = get_model_permission_codename(GlobalPagePermission, action=action)

    if not user.has_perm(codename):
        return False

    if not get_cms_setting('PERMISSION'):
        return True

    has_perm = (
        GlobalPagePermission
        .objects
        .get_with_change_permissions(user, site.pk)
        .exists()
    )
    return has_perm


def _global_permission_flags(queryset):
    """OR together the ``can_*`` flags of every row in ``queryset``."""
    flags = GlobalPagePermission.get_all_permissions()
    granted = set()

    for row in queryset.values(*flags):
        granted.update(flag for flag in flags if row[flag])
    return granted


def _managed_global_permission_flags(queryset):
    """Like :func:`_global_permission_flags`, but empty without ``can_change_permissions``.

    Holding a flag on a site is not enough to hand it out there: the user must
    also be allowed to manage permissions on that site.
    """
    granted = _global_permission_flags(queryset)
    return granted if "can_change_permissions" in granted else set()


def get_grantable_global_permissions(user, site_ids=None):
    """Return the ``can_*`` flags ``user`` may hand out through a global permission.

    A delegated permission manager must never grant a right they do not hold
    themselves (see ``docs/explanation/permissions.rst``), so what is grantable
    depends on the sites the grant would cover:

    * ``site_ids=None`` -- the union of the flags the user holds on any site.
      The widest set they could ever grant, used to decide which fields to
      offer at all.
    * ``site_ids=[]`` -- an empty ``GlobalPagePermission.sites`` means "every
      site", so granting requires an equally unrestricted grant of the flag.
    * a non-empty list -- the flags held on *every* one of those sites. A flag
      held on one site alone cannot be used to grant it on another.

    For ``[]`` and a list of sites, nothing is grantable on a site where the user
    lacks ``can_change_permissions``, so ``"can_change_permissions" in result``
    tells whether the user may manage permissions on all of those sites.

    In every case a flag is only grantable if the user also holds the Django
    model permissions that page actions require alongside it.
    """
    all_flags = set(GlobalPagePermission.get_all_permissions())

    if not user or not user.is_authenticated:
        return set()

    if user.is_superuser or not get_cms_setting('PERMISSION'):
        return all_flags

    if site_ids is None:
        held = _global_permission_flags(GlobalPagePermission.objects.with_user(user))
    elif not site_ids:
        held = _managed_global_permission_flags(
            GlobalPagePermission.objects.with_user(user).filter(sites__isnull=True)
        )
    else:
        held = all_flags
        for site_id in site_ids:
            held &= _managed_global_permission_flags(
                GlobalPagePermission.objects.get_with_site(user, site_id)
            )
            if not held:
                break
    return held & _flags_with_django_permissions(user)


# ``can_view`` has no Django permission counterpart: viewing restricted pages
# is governed by CMS permissions alone.
_global_permission_actions = {
    "can_add": "add_page",
    "can_change": "change_page",
    "can_delete": "delete_page",
    "can_publish": "publish_page",
    "can_change_advanced_settings": "change_page_advanced_settings",
    "can_change_permissions": "change_page_permissions",
    "can_move_page": "move_page",
}


def _flags_with_django_permissions(user):
    """Return the ``can_*`` flags whose Django model permissions ``user`` holds.

    A CMS flag alone does not let a user act: the page permission checks also
    require the corresponding Django permissions (``auth_permission_required``).
    A manager holding the flag but not the Django permission does not have the
    right, so they must not be able to hand it out either.
    """
    from cms.utils.page_permissions import _django_permissions_by_action

    return {
        flag for flag in GlobalPagePermission.get_all_permissions()
        if flag not in _global_permission_actions
        or user.has_perms(_django_permissions_by_action[_global_permission_actions[flag]])
    }


def _permission_scope_is_covered(page, grant_on, permission_tuples):
    """Check coverage of a scope, including pages that may be created later.

    Only grants anchored at the page or its ancestors can cover every future
    branch. Their scopes are depth intervals, whose union must cover the
    requested interval. Separate page-only and descendants grants can therefore
    jointly authorize a page-and-descendants grant.
    """
    from cms.models.permissionmodels import (
        ACCESS_CHILDREN,
        ACCESS_DESCENDANTS,
        ACCESS_PAGE,
        ACCESS_PAGE_AND_CHILDREN,
        ACCESS_PAGE_AND_DESCENDANTS,
    )

    offsets = {
        ACCESS_PAGE: (0, 0),
        ACCESS_CHILDREN: (1, 1),
        ACCESS_PAGE_AND_CHILDREN: (0, 1),
        ACCESS_DESCENDANTS: (1, float('inf')),
        ACCESS_PAGE_AND_DESCENDANTS: (0, float('inf')),
    }
    if grant_on not in offsets:
        return False
    start, end = (page.depth + offset for offset in offsets[grant_on])
    intervals = []
    for scope, path in permission_tuples:
        if scope in offsets and page.path.startswith(path):
            depth = len(path) // page.steplen
            intervals.append(tuple(depth + offset for offset in offsets[scope]))
    for lower, upper in sorted(intervals):
        if lower > start:
            return False
        if upper >= start:
            if upper >= end:
                return True
            start = upper + 1
    return False


def get_grantable_page_permissions(user, page, grant_on):
    """Return flags a manager may delegate throughout a page permission scope.

    View restrictions require permission-management authority, rather than an
    explicit can_view grant: managers can also restrict otherwise public pages.
    Editing flags still require the corresponding CMS and Django permissions.
    """
    from cms.models.permissionmodels import ACCESS_CHOICES

    if not user or not user.is_authenticated or grant_on not in dict(ACCESS_CHOICES):
        return set()
    all_flags = set(PagePermission.get_all_permissions())
    if user.is_superuser or not get_cms_setting('PERMISSION'):
        return all_flags

    site = page.site
    global_actions = get_global_actions_for_user(user, site)
    page_actions = get_page_actions_for_user(user, site)
    django_flags = _flags_with_django_permissions(user)
    granted = {
        flag for flag, action in _global_permission_actions.items()
        if flag in django_flags and (
            action in global_actions
            or _permission_scope_is_covered(page, grant_on, page_actions.get(action, ()))
        )
    }
    if 'can_change_permissions' not in granted:
        return set()
    return granted | {'can_view'}


def user_can_add_global_permissions(user, site):
    return _has_global_permission(user, site, action='add')


def user_can_change_global_permissions(user, site):
    return _has_global_permission(user, site, action='change')


def user_can_delete_global_permissions(user, site):
    return _has_global_permission(user, site, action='delete')


def get_user_permission_level(user, site):
    """
    Returns highest user level from the page/permission hierarchy on which
    user haves can_change_permission. Also takes look into user groups. Higher
    level equals to lower number. Users on top of hierarchy have level 0. Level
    is the same like page.depth attribute.

    Example:
                              A,W                    level 0
                            /    \
                          user    B,GroupE           level 1
                        /     \
                      C,X     D,Y,W                  level 2

        Users A, W have user level 0. GroupE and all its users have user level 1
        If user D is a member of GroupE, their user level will be 1, otherwise is
        2.

    """
    if not user.is_authenticated:
        raise NoPermissionsException

    if user.is_superuser or not get_cms_setting('PERMISSION'):
        return ROOT_USER_LEVEL

    has_global_perms = (
        GlobalPagePermission
        .objects
        .get_with_change_permissions(user, site.pk)
        .exists()
    )

    if has_global_perms:
        return ROOT_USER_LEVEL

    try:
        permission = (
            PagePermission
            .objects
            .get_with_change_permissions(user, site)
            .select_related('page')
            .order_by('page__path')
        )[0]
    except IndexError:
        # user isn't assigned to any node
        raise NoPermissionsException
    return permission.page.depth


def cached_func(func):
    @wraps(func, assigned=available_attrs(func))
    def cached_func(user, *args, **kwargs):
        from cms.cache.permissions import get_cache_permission_version

        func_cache_name = '_djangocms_cached_func_%s' % func.__name__
        func_version_name = '%s_version' % func_cache_name
        version = get_cache_permission_version()

        if not hasattr(user, func_cache_name) or getattr(user, func_version_name, None) != version:
            cached_func = lru_cache(maxsize=None)(func)
            setattr(user, func_cache_name, cached_func)
            setattr(user, func_version_name, version)
        return getattr(user, func_cache_name)(user, *args, **kwargs)

    # Allows us to access the un-cached function
    cached_func.without_cache = func
    return cached_func


def clear_func_cache(user, func):
    func_cache_name = '_djangocms_cached_func_%s' % func.__name__
    if hasattr(user, func_cache_name):
        delattr(user, func_cache_name)
    func_version_name = '%s_version' % func_cache_name
    if hasattr(user, func_version_name):
        delattr(user, func_version_name)


def clear_permission_lru_caches(user):
    """
    Clear all python lru caches used by the permission system
    """
    clear_func_cache(user, get_global_actions_for_user)
    clear_func_cache(user, get_page_actions_for_user)
    clear_func_cache(user, get_cached_page_actions_for_user)


@cached_func
def get_global_actions_for_user(user, site):
    actions = set()
    global_perms = (
        GlobalPagePermission
        .objects
        .get_with_site(user, site.pk)
    )

    for global_perm in global_perms.iterator():
        actions.update(global_perm.get_configured_actions())
    return actions


@cached_func
def get_page_actions_for_user(user, site):
    actions = defaultdict(list)

    page_permissions = (
        PagePermission
        .objects
        .with_user(user)
        .select_related('page')
        .filter(page__site=site)
    )

    for perm in page_permissions.iterator():
        permission_tuple = perm.grant_on, perm.page.path
        for action in perm.get_configured_actions():
            actions[action].append(permission_tuple)
    return actions


@cached_func
def get_cached_page_actions_for_user(user, site):
    """Like :func:`get_page_actions_for_user`, but shared through the permission cache.

    All actions are read, and if needed written, in one round trip to the cache
    backend. The result maps each action to a :class:`PermissionTupleList`.
    """
    from cms.cache.permissions import PERMISSION_KEYS, get_permission_caches, set_permission_caches

    cached = get_permission_caches(user, site, PERMISSION_KEYS)

    if len(cached) < len(PERMISSION_KEYS):
        page_actions = get_page_actions_for_user(user, site)
        cached = {action: list(page_actions[action]) for action in PERMISSION_KEYS}
        set_permission_caches(user, site, cached)
    return {action: PermissionTupleList(perm_tuples) for action, perm_tuples in cached.items()}


def has_global_permission(user, site, action, use_cache=True):
    if use_cache:
        actions = get_global_actions_for_user(user, site)
    else:
        actions = get_global_actions_for_user.without_cache(user, site)
    return action in actions


def _editing_grant_q(prefix="pagepermission__"):
    """
    Match page permission rows that grant at least one editing right.

    A view restriction (``can_view`` only) names who may *read* a page. Its
    recipients are not limited to the manager's subordinates, so such a row
    must never make its user or group subordinate: otherwise a manager could
    pick any account, restrict a page to it, and then manage - and take over -
    that account.
    """
    q = Q()
    for flag in PagePermission.get_all_permissions():
        if flag != "can_view":
            q |= Q(**{f"{prefix}{flag}": True})
    return q


def _without_editing_grant_q(field):
    """
    Match the users or groups (``field``) holding no editing right on any page.

    This is what "not assigned to any page" means for an account its manager
    created: a view restriction grants no editing right, so naming the account
    in one must not take it out of its creator's hands.
    """
    assigned = PagePermission.objects.filter(
        _editing_grant_q(prefix=""), page__isnull=False, **{f"{field}__isnull": False}
    )
    return ~Q(pk__in=assigned.values(field))


def _granting_any_right(permissions):
    """
    Narrows page or global ``permissions`` to the rows with at least one
    ``can_*`` flag set. A row with every flag disabled grants nothing.
    """
    granting = Q()
    for field in permissions.model._meta.get_fields():
        # Covers the flags outside ``get_all_permissions()``, too (``can_recover_page``).
        if field.name.startswith("can_"):
            granting |= Q(**{field.name: True})
    return permissions.filter(granting)


def _holders(model, page_permissions, global_permissions):
    """
    Returns the users or groups (``model``) holding any of the given page or
    global permissions. Users also hold the permissions of their groups.

    Rows granting no right at all are ignored: there is nothing to take over
    from their holder, so they must not put an account out of reach.
    """
    held = (
        Q(pagepermission__in=_granting_any_right(page_permissions))
        | Q(globalpagepermission__in=_granting_any_right(global_permissions))
    )
    groups = Group.objects.filter(held)
    if model is Group:
        return groups
    return model.objects.filter(held | Q(groups__in=groups))


def _beyond_managed_sites(user, model):
    """
    Returns the users or groups (``model``) holding page or global permissions
    on sites where ``user`` does not manage permissions globally. Nobody is
    beyond the reach of a superuser or of a global permission with no sites
    selected, which covers every site.
    """
    grants = GlobalPagePermission.objects.with_user(user).filter(can_change_permissions=True)
    if user.is_superuser or not get_cms_setting('PERMISSION') or grants.filter(sites__isnull=True).exists():
        return model.objects.none()

    other_sites = Site.objects.exclude(pk__in=grants.values('sites'))
    return _holders(
        model,
        PagePermission.objects.filter(page__site__in=other_sites),
        # No sites selected: the permission covers every site.
        GlobalPagePermission.objects.filter(Q(sites__isnull=True) | Q(sites__in=other_sites)),
    )


def _beyond_managed_pages(user, site, model):
    """
    Returns the users or groups (``model``) holding permissions beyond the part
    of the page tree where ``user`` manages permissions: any global permission,
    or a page permission whose scope is not covered by it. A page permission
    counts with its full scope (``grant_on``), not only with the page it is
    attached to: one reaching to descendants the user does not manage lies
    beyond, as does one higher up, in another branch, or on another site.
    """
    from cms.utils.page_permissions import get_change_permissions_perm_tuples

    managed = get_change_permissions_perm_tuples(user, site, check_global=False)
    # Only permissions attached at or below a page the user manages can be
    # covered; their scope is compared to the user's combined scopes.
    anchored = Q()
    for _grant_on, path in managed:
        anchored |= Q(page__path__startswith=path)
    candidates = PagePermission.objects.filter(anchored).select_related('page') if managed else ()
    covered = [
        permission.pk for permission in candidates
        if _permission_scope_is_covered(permission.page, permission.grant_on, managed)
    ]
    return _holders(
        model,
        PagePermission.objects.filter(page__isnull=False).exclude(pk__in=covered),
        GlobalPagePermission.objects.all(),
    )


def _beyond_unassigned(model):
    """
    Returns the users or groups (``model``) holding any global permission or
    any permission on a page. They are beyond the reach of a user who manages
    permissions nowhere and only sees the unassigned accounts they created.
    """
    return _holders(
        model,
        PagePermission.objects.filter(page__isnull=False),
        GlobalPagePermission.objects.all(),
    )


def get_subordinate_users(user, site):
    """
    Returns users queryset, containing all subordinate users to given user
    including users created by given user and not assigned to any page.

    Not assigned users must be returned, because they shouldn't get lost, and
    user should still have possibility to see them.

    Only users created_by given user which are on the same, or lover level are
    returned.

    A user holding permissions beyond those pages - a global permission, or a
    page permission higher up, in another branch, on another site or reaching
    to pages the given user does not manage - is not subordinate, also if the permission is held through a group: managing that
    account would hand over rights the user has no authority on.

    The same holds for a user managing permissions nowhere, who only sees the
    unassigned users they created: once such an account holds a global
    permission, or any permission through a group, it is not subordinate.

    If user is a superuser, or has global permissions on all sites, then they
    can see all the users.

    If user has global permissions on some sites only, they can see the users
    whose page and global permissions all lie within those sites. A user who
    also holds permissions on another site - or on all sites - is not
    subordinate: managing that account would hand over rights on a site the
    user does not manage. Users holding no permissions at all belong to no
    site and remain visible.

    Only page permissions granting an editing right count. A view restriction
    does not make its recipient subordinate, nor does one on the pages the
    given user manages end the subordination of a user they created.

    Superusers are never subordinate to a non-superuser, no matter how many
    permissions the latter holds. Otherwise a delegated administrator could
    manage - and take over - a superuser account.

    This function is currently used in PagePermissionInlineAdminForm for limit
    users in permission combobox.

    Example:
                              A,W                    level 0
                            /    \
                          user    B,GroupE           level 1
                Z       /     \
                      C,X     D,Y,W                  level 2

        Rules: W was created by user, Z was created by user, but is not assigned
        to any page.

        Will return [user, C, X, D, Y, Z]. W was created by user, but is also
        assigned to higher level.
    """
    from cms.utils.page_permissions import get_change_permissions_perm_tuples

    def without_superusers(qs):
        # A non-superuser must never be handed a superuser as a subordinate:
        # being able to manage the account means being able to take it over.
        if user.is_superuser:
            return qs
        return qs.exclude(is_superuser=True)

    try:
        user_level = get_user_permission_level(user, site)
    except NoPermissionsException:
        # user has no Global or Page permissions.
        # return only staff users created by user
        # whose page permission record has no page attached.
        qs = get_user_model().objects.distinct().filter(
            Q(is_staff=True) & Q(pageuser__created_by=user) & Q(pagepermission__page=None)
        )
        qs = qs.exclude(pk=user.pk).exclude(groups__user__pk=user.pk)
        qs = qs.exclude(pk__in=_beyond_unassigned(get_user_model()))
        return without_superusers(qs)

    if user_level == ROOT_USER_LEVEL:
        # Global permissions on some sites do not reach the accounts holding
        # permissions on other sites.
        User = get_user_model()
        return without_superusers(User.objects.exclude(pk__in=_beyond_managed_sites(user, User)))

    from cms.models import PermissionTuple
    allow_list = Q()
    for perm_tuple in get_change_permissions_perm_tuples(user, site, check_global=False):
        allow_list |= PermissionTuple(perm_tuple).allow_list("pagepermission__page")

    # normal query
    qs = get_user_model().objects.distinct().filter(
        Q(is_staff=True) & (
            allow_list & Q(pagepermission__page__depth__gte=user_level) & _editing_grant_q()
        ) | (
            Q(pageuser__created_by=user) & _without_editing_grant_q("user")
        )
    )
    qs = qs.exclude(pk=user.pk).exclude(groups__user__pk=user.pk)
    qs = qs.exclude(pk__in=_beyond_managed_pages(user, site, get_user_model()))
    return without_superusers(qs)


def get_subordinate_groups(user, site):
    """
    Similar to get_subordinate_users, but returns queryset of Groups instead
    of Users.

    As for users, global permissions on some sites only do not make the groups
    subordinate which hold permissions on another site, or on all sites, and
    page permissions do not make the groups subordinate which hold permissions
    beyond the pages they cover.
    """
    from cms.utils.page_permissions import get_change_permissions_perm_tuples

    try:
        user_level = get_user_permission_level(user, site)
    except NoPermissionsException:
        # user has no Global or Page permissions.
        # return only groups created by user
        # whose page permission record has no page attached.
        groups = (
            Group
            .objects
            .filter(
                Q(pageusergroup__created_by=user) & Q(pagepermission__page__isnull=True)
            )
            .distinct()
        )
        # no permission no records
        # page_id_allow_list is empty
        return groups.exclude(pk__in=_beyond_unassigned(Group))

    if user_level == ROOT_USER_LEVEL:
        return Group.objects.exclude(pk__in=_beyond_managed_sites(user, Group))

    from cms.models import PermissionTuple
    allow_list = Q()
    for perm_tuple in get_change_permissions_perm_tuples(user, site, check_global=False):
        allow_list |= PermissionTuple(perm_tuple).allow_list("pagepermission__page")

    return Group.objects.distinct().filter(
        (
            allow_list & Q(pagepermission__page__depth__gte=user_level) & _editing_grant_q()
        ) | (
            Q(pageusergroup__created_by=user) & _without_editing_grant_q("group")
        )
    ).exclude(pk__in=_beyond_managed_pages(user, site, Group))


def get_assignable_groups(user, site):
    """
    Returns the groups ``user`` may add to an account they manage: the groups
    they are a member of themselves, without the ones holding permissions
    beyond the reach of ``user`` on ``site`` - the same boundary which
    :func:`get_subordinate_groups` draws.

    Being a member of a group gives its rights, not the authority to hand
    them on: adding a subordinate account to a group which holds permissions
    on another site, or beyond the pages the user manages, would grant what
    the user may not grant directly.
    """
    groups = user.groups.all()
    if user.is_superuser or not get_cms_setting('PERMISSION'):
        return groups

    try:
        user_level = get_user_permission_level(user, site)
    except NoPermissionsException:
        beyond = _beyond_unassigned(Group)
    else:
        if user_level == ROOT_USER_LEVEL:
            beyond = _beyond_managed_sites(user, Group)
        else:
            beyond = _beyond_managed_pages(user, site, Group)
    return groups.exclude(pk__in=beyond)


def has_plugin_permission(user, plugin_type, permission_type):
    """
    Checks that a user has permissions for the plugin-type given to perform
    the action defined in permission_type
    permission_type should be 'add', 'change' or 'delete'.
    """
    from cms.plugin_pool import plugin_pool
    try:
        plugin_class = plugin_pool.get_plugin(plugin_type)
        codename = get_model_permission_codename(
            plugin_class.model,
            action=permission_type,
        )
        return user.has_perm(codename)
    except KeyError:
        # Grant all permissions for uninstalled plugins, so they do not block
        # emptying placeholders.
        return True
