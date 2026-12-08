"""Hide single fields of a response from people who lack a permission.

`@requires` decides who may call a view. These decide what a person who may call it gets back, so one
broad endpoint can serve everyone and still keep (say) costs from the people who may not see them.
A field is shown when the person holds its permission, or has an approved temporary grant for it.
A grant is not spent by reading a field: there is no action to spend it on.
"""
from .catalogue import catalogue


def holds(request, code):
    """The person holds `code`, from their role or an approved temporary grant (which this does not spend).
    For a yes/no that is not a field: a flag in a response, a branch in a view."""
    access = getattr(request, 'access', None)
    return bool(access) and (code in access.permissions or code in (access.grants or {}))


class FieldPermissionsMixin:
    """Put it first on a DRF serializer: `class SKUSerializer(FieldPermissionsMixin, ModelSerializer)`, and say
    `field_permissions = {'standardCost': COSTING_VIEW}`. The field is then not on the serializer at all for
    anyone without the permission, so it is left out of what is returned and ignored in what is sent.

    It needs `context={'request': request}`. Without a request every gated field is dropped, so a call
    that forgot it hides data instead of leaking it. A code that is not in the catalogue fails at import."""

    field_permissions: dict = {}

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        catalogue.requires(*cls.field_permissions.values())
        catalogue.in_code.update(cls.field_permissions.values())

    def get_fields(self):
        return restrict_fields(super().get_fields(), self.context.get('request'), self.field_permissions)


def restrict_fields(data, request, rules):
    """The same for data that is not a serializer's: a dict, or a list of dicts, and `rules` like
    `{'price': ORDERS_PRICES}`. Returns a copy without the top-level keys the person may not see; it does
    not look inside nested values. A code that is not in the catalogue raises ValueError."""
    catalogue.requires(*rules.values())
    hidden = {name for name, code in rules.items() if not holds(request, code)}
    if isinstance(data, (list, tuple)):
        return [restrict_fields(item, request, rules) for item in data]
    return {k: v for k, v in data.items() if k not in hidden}
