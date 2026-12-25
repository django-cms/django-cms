from django.db import models

from cms.models import CMSPlugin
from cms.models.fields import PlaceholderField


class PlaceholderReference(CMSPlugin):
    cmsplugin_ptr = models.OneToOneField(
        CMSPlugin,
        on_delete=models.CASCADE,
        related_name='cms_placeholderreference',
        parent_link=True,
    )
    name = models.CharField(max_length=255)
    placeholder_ref = PlaceholderField(slotname='clipboard')

    def has_placeholder_change_permission(self, user):
        """The reference's own placeholder holds the plugins copied by "Copy all".
        It is part of a clipboard, so access to it follows access to the
        placeholder holding the reference plugin (the owner's clipboard) and
        not the model permission, which is shared by all editors."""
        if self.placeholder_id is None:
            return user.is_superuser
        return self.placeholder.has_change_permission(user)

    class Meta:
        app_label = 'cms'

    def __str__(self):
        return self.name

    def move_to(self, placeholder, language):
        for plugin in self.placeholder_ref.get_plugins():
            plugin.placeholder = placeholder
            plugin.language = language
            plugin.save()

    def move_from(self, placeholder, language):
        for plugin in placeholder.get_plugins():
            plugin.placeholder = self.placeholder_ref
            plugin.language = language
            plugin.save()
