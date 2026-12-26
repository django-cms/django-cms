import warnings
from collections import Counter

from django.db import models
from django.db.models import Case, F, When

from cms.exceptions import NoHomeFound
from cms.pages.mptree import get_queryset_base, get_tree_backend

# The cms.models.query compatibility shim also re-exports these imports.
__all__ = [
    "Case", "Counter", "F", "NoHomeFound", "PageQuerySet", "When",
    "get_queryset_base", "get_tree_backend", "models", "warnings",
]


class PageQuerySet(get_queryset_base()):

    node_warning = ("As of django CMS 5.0 the Page model does not have a node property anymore. "
                    "Use the related fields directly.")

    def get_descendants(self, parent=None):
        if parent is None:
            return self.all()

        if parent.is_leaf():
            # leaf nodes have no children
            return self.none()
        return self.filter(path__startswith=parent.path, depth__gte=parent.depth)

    def on_site(self, site=None):
        from django.contrib.sites.models import Site

        if site is None:
            site = Site.objects.get_current()
        return self.filter(site=site)

    def get_home(self, site=None):
        try:
            home = self.on_site(site).distinct().get(is_home=True)
        except self.model.DoesNotExist:
            raise NoHomeFound('No Root page found')
        return home

    def has_apphooks(self):
        """
        Returns True if any page on this queryset has an apphook attached.
        """
        return self.exclude(application_urls=None).exclude(application_urls='').exists()

    def root_only(self):
        return self.filter(depth=1)
