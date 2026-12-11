"""Field-level permissions: python -m pytest tests (needs Django and djangorestframework)."""
from types import SimpleNamespace
from unittest.mock import patch

import django
import pytest
from django.conf import settings

if not settings.configured:
    settings.configure(INSTALLED_APPS=[])
    django.setup()

from django.http import JsonResponse  # noqa: E402
from django.test import RequestFactory, override_settings  # noqa: E402
from rest_framework import serializers  # noqa: E402

from loopin_agent import FieldPermissionsMixin, holds, permission, restrict_fields, signed_in, spend  # noqa: E402
from loopin_agent.access.client import AccessClient  # noqa: E402
from loopin_agent.access.middleware import AccessMiddleware  # noqa: E402
from loopin_agent.access.testing import stub_access  # noqa: E402

COSTING = permission('costing.view', 'View costs')


class Part(FieldPermissionsMixin, serializers.Serializer):
    code = serializers.CharField()
    cost = serializers.IntegerField(required=False)
    field_permissions = {'cost': COSTING}


def who(permissions=(), grants=()):
    return SimpleNamespace(access=SimpleNamespace(permissions=frozenset(permissions), grants={g: {} for g in grants}))


ROW = {'code': 'A1', 'cost': 5}


def test_serializer_hides_field_without_permission_and_shows_it_with():
    assert Part(ROW, context={'request': who()}).data == {'code': 'A1'}
    assert Part(ROW, context={'request': who([COSTING])}).data == ROW
    assert Part([ROW, ROW], many=True, context={'request': who([COSTING], )}).data == [ROW, ROW]


def test_grant_unlocks_and_no_request_fails_closed():
    assert 'cost' in Part(ROW, context={'request': who(grants=[COSTING])}).data
    assert Part(ROW).data == {'code': 'A1'}


def test_sent_value_is_ignored_without_permission():
    s = Part(data={'code': 'A1', 'cost': 9}, context={'request': who()})
    assert s.is_valid() and s.validated_data == {'code': 'A1'}


def test_restrict_fields_dict_and_list_without_changing_the_input():
    assert restrict_fields(ROW, who(), {'cost': COSTING}) == {'code': 'A1'}
    assert restrict_fields([ROW], who([COSTING]), {'cost': COSTING}) == [ROW]
    assert ROW == {'code': 'A1', 'cost': 5}


def test_unknown_code_fails():
    with pytest.raises(ValueError):
        restrict_fields(ROW, who(), {'cost': 'nope.view'})
    with pytest.raises(ValueError):
        type('Bad', (FieldPermissionsMixin, serializers.Serializer), {'field_permissions': {'x': 'nope.view'}})


def test_holds_is_yes_no_for_permission_grant_and_nothing():
    assert holds(who([COSTING]), COSTING) and holds(who(grants=[COSTING]), COSTING)
    assert not holds(who(), COSTING) and not holds(None, COSTING)


def test_field_and_in_code_permissions_count_as_used():
    from loopin_agent.access.catalogue import catalogue
    flag = permission('flag.view', 'See a flag', in_code=True)
    assert COSTING in catalogue.in_code          # from Part's field_permissions
    assert flag in catalogue.in_code
    assert permission('other.view', 'Other') not in catalogue.in_code


@override_settings(
    LOOPIN_AGENT={'URL': 'http://access.test', 'AGENT_KEY': 'k', 'PREFIXES': ['/api/']})
def test_spend_uses_a_grant_only_when_the_role_lacks_the_code_and_gives_it_back_on_an_error():
    @signed_in
    def view(request):
        ok = spend(request, COSTING)
        return JsonResponse({'ok': ok, 'spent': len(getattr(request, 'loopin_spent', []))},
                            status=200 if request.GET.get('fail') is None else 400)

    middleware = AccessMiddleware(lambda request: middleware.process_view(request, view, (), {}) or view(request))
    call = lambda query='': middleware(RequestFactory().get(f'/api/x/{query}', HTTP_AUTHORIZATION='Bearer t'))  # noqa: E731
    with stub_access([COSTING]):
        assert call().content == b'{"ok": true, "spent": 0}'          # the role gives it: nothing spent
    with stub_access():
        assert call().content == b'{"ok": false, "spent": 0}'         # neither
    with stub_access(grants=[COSTING]), patch.object(AccessClient, 'release') as release:
        assert call().content == b'{"ok": true, "spent": 1}'          # the grant is used
        release.assert_not_called()
        call('?fail=1')
        release.assert_called_once_with('t', f'grant-{COSTING}')     # the action failed: given back
