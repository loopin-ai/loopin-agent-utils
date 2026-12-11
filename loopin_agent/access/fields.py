"""Hide single fields of a response from people who lack a permission, or companies without a feature; and ask,
anywhere in the code a request runs, whether the company has a feature or which value a setting has.

`@requires` decides who may call a view. These decide what a person who may call it gets back, so one
broad endpoint can serve everyone and still keep (say) costs from the people who may not see them.
A field is shown when the person holds its permission, or has an approved temporary grant for it.
A grant is not spent by reading a field: there is no action to spend it on.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from types import SimpleNamespace

from .catalogue import catalogue
from .client import AccessRefused

# The Access of the request being served (set by the middleware), or what `using_features` gives.
current_access = ContextVar('loopin_access', default=None)


def holds(request, code):
    """The person holds `code`, from their role or an approved temporary grant (which this does not spend).
    For a yes/no that is not a field: a flag in a response, a branch in a view."""
    access = getattr(request, 'access', None)
    return bool(access) and (code in access.permissions or code in (access.grants or {}))


def spend(request, code):
    """The person may do `code` now: from their role, or by spending one use of an approved grant for it. For a
    permission an action needs only sometimes, so it cannot be on the route (`@requires` spends those itself): call it
    once, where the view decides the action needs `code`. A use spent here is given back if the response is an error
    (400 or more), as the middleware does. False when there is neither, or the grant is used up meanwhile; raises
    AccessUnavailable when the service cannot be reached."""
    access = getattr(request, 'access', None)
    if not access:
        return False
    if code in access.permissions:
        return True
    if code not in (access.grants or {}):
        return False
    token = request.META.get('HTTP_AUTHORIZATION', '').split()[-1]
    try:
        grant = request.loopin_client.consume(token, code)
    except AccessRefused:
        return False
    request.loopin_spent = [*getattr(request, 'loopin_spent', []), (token, grant['id'])]
    return True


def has_feature(key):
    """The company of the request being served has the feature `key` in effect. Raises LookupError outside a request
    (wrap such code in `using_features`) and ValueError for a key that is not registered."""
    if key not in catalogue.features:
        raise ValueError(f'Not a registered feature: {key}')
    access = current_access.get()
    if access is None:
        raise LookupError('No request is being served: wrap this in using_features(...)')
    return key in access.features


def setting_value(key):
    """The value of the setting `key` for the company of the request being served: its own, else the default."""
    if key not in catalogue.settings:
        raise ValueError(f'Not a registered setting: {key}')
    access = current_access.get()
    if access is None:
        raise LookupError('No request is being served: wrap this in using_features(...)')
    return access.settings.get(key, catalogue.settings[key][3])


@contextmanager
def using_features(features=(), settings=None):
    """Answer `has_feature` and `setting_value` from these inside the block: for work that runs outside a request,
    such as a background job given the features of the request that started it."""
    token = current_access.set(SimpleNamespace(features=frozenset(features), settings=dict(settings or {})))
    try:
        yield
    finally:
        current_access.reset(token)


class FieldPermissionsMixin:
    """Put it first on a DRF serializer: `class SKUSerializer(FieldPermissionsMixin, ModelSerializer)`, and say
    `field_permissions = {'standardCost': COSTING_VIEW}`. The field is then not on the serializer at all for
    anyone without the permission, so it is left out of what is returned and ignored in what is sent.

    `field_features = {'platenLengthMm': MOULD_FIT}` does the same for a company that does not have the feature.

    It needs `context={'request': request}`. Without a request every gated field is dropped, so a call
    that forgot it hides data instead of leaking it. A code that is not in the catalogue fails at import."""

    field_permissions: dict = {}
    field_features: dict = {}

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if cls.field_permissions:  # a serializer may gate fields by feature only
            catalogue.requires(*cls.field_permissions.values())
        catalogue.in_code.update(cls.field_permissions.values())
        if unknown := sorted(set(cls.field_features.values()) - catalogue.features.keys()):
            raise ValueError(f'Not a registered feature: {", ".join(unknown)}')

    def get_fields(self):
        request = self.context.get('request')
        on = getattr(getattr(request, 'access', None), 'features', frozenset())
        return {name: field for name, field in restrict_fields(super().get_fields(), request, self.field_permissions).items()
                if name not in self.field_features or self.field_features[name] in on}


def restrict_fields(data, request, rules):
    """The same for data that is not a serializer's: a dict, or a list of dicts, and `rules` like
    `{'price': ORDERS_PRICES}`. Returns a copy without the top-level keys the person may not see; it does
    not look inside nested values. A code that is not in the catalogue raises ValueError."""
    if rules:
        catalogue.requires(*rules.values())
    hidden = {name for name, code in rules.items() if not holds(request, code)}
    if isinstance(data, (list, tuple)):
        return [restrict_fields(item, request, rules) for item in data]
    return {k: v for k, v in data.items() if k not in hidden}
