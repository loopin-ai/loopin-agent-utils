"""Field-level permissions: python -m pytest tests (needs Django and djangorestframework)."""
from types import SimpleNamespace

import django
import pytest
from django.conf import settings

if not settings.configured:
    settings.configure(INSTALLED_APPS=[])
    django.setup()

from rest_framework import serializers  # noqa: E402

from loopin_agent import FieldPermissionsMixin, holds, permission, restrict_fields  # noqa: E402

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
