"""Features and settings: python -m pytest tests (needs Django and djangorestframework)."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import django
import pytest
from django.conf import settings

if not settings.configured:
    settings.configure(INSTALLED_APPS=[])
    django.setup()

from django.http import JsonResponse  # noqa: E402
from django.test import RequestFactory, override_settings  # noqa: E402
from rest_framework import serializers  # noqa: E402

from loopin_agent import (FieldPermissionsMixin, feature, has_feature, permission, requires_feature,  # noqa: E402
                          setting, setting_value, signed_in, using_features)
from loopin_agent.access.catalogue import PermissionCatalogue  # noqa: E402
from loopin_agent.access.client import AccessClient  # noqa: E402
from loopin_agent.access.testing import stub_access  # noqa: E402

FINISHING = feature('finishing', 'Finishing')
OEE = feature('oee', 'OEE', requires=[FINISHING])
PLANNER = setting('planner', 'Planner', choices=['standard', 'talbros'], default='standard')
CLOSE_FINISHING = permission('close.finishing', 'Fill in finishing', feature=FINISHING)


class Press(FieldPermissionsMixin, serializers.Serializer):
    name = serializers.CharField()
    width = serializers.IntegerField(required=False)
    field_features = {'width': FINISHING}


def test_declarations_are_checked_at_import():
    fresh = PermissionCatalogue()
    with pytest.raises(ValueError):
        fresh.add_feature('oee', 'OEE', requires=['finishing'])  # what it needs must come first
    with pytest.raises(ValueError):
        fresh.add_setting('planner', 'Planner', choices=['standard'], default='other')
    with pytest.raises(ValueError):
        fresh.add_permission('a.b', 'A', feature='nope')
    with pytest.raises(ValueError):
        type('Bad', (FieldPermissionsMixin, serializers.Serializer), {'field_features': {'x': 'nope'}})


def test_the_types_file_lists_features_only_when_there_are_some():
    fresh = PermissionCatalogue()
    fresh.add_permission('orders.view', 'View')
    assert 'FEATURES' not in fresh.typescript()
    fresh.add_feature('finishing', 'Finishing')
    assert "  FINISHING: 'finishing'," in fresh.typescript()


def test_has_feature_and_setting_value_read_the_company_being_served():
    with using_features([FINISHING], {'planner': 'talbros'}):
        assert has_feature(FINISHING) and not has_feature(OEE)
        assert setting_value(PLANNER) == 'talbros'
    with using_features():
        assert setting_value(PLANNER) == 'standard'  # not set: the default
    with pytest.raises(LookupError):
        has_feature(FINISHING)  # no request and no using_features block


def test_a_field_is_hidden_from_a_company_without_its_feature():
    def request(features):
        return SimpleNamespace(access=SimpleNamespace(features=frozenset(features), permissions=frozenset(), grants={}))
    row = {'name': '22A', 'width': 40}
    assert Press(row, context={'request': request([])}).data == {'name': '22A'}
    assert Press(row, context={'request': request([FINISHING])}).data == row


@override_settings(LOOPIN_AGENT={'URL': 'http://access.test', 'AGENT_KEY': 'k', 'PREFIXES': ['/api/']})
def test_the_middleware_refuses_a_view_whose_feature_is_off():
    from loopin_agent.access.middleware import AccessMiddleware

    @requires_feature(OEE)
    @signed_in
    def view(request):
        return JsonResponse({'oee': has_feature(OEE)})  # readable anywhere while the request is served

    middleware = AccessMiddleware(lambda request: middleware.process_view(request, view, (), {}) or view(request))
    request = lambda: RequestFactory().get('/api/oee/', HTTP_AUTHORIZATION='Bearer t')  # noqa: E731
    with stub_access(features=[FINISHING]):
        refused = middleware(request())
        assert refused.status_code == 403 and b'feature_off' in refused.content
    with stub_access(features=[FINISHING, OEE]):
        assert middleware(request()).content == b'{"oee": true}'


def test_publishing_sends_features_only_from_an_agent_that_has_some():
    sent = []
    session = MagicMock()
    session.put.side_effect = lambda url, json, **kw: sent.append(json) or MagicMock(status_code=200, json=lambda: {})
    client = AccessClient('http://access.test', 'k', session=session)
    fresh = PermissionCatalogue()
    fresh.add_permission('orders.view', 'View')
    client.publish(fresh)
    assert sent[-1] == {'permissions': [{'code': 'orders.view', 'name': 'View', 'description': ''}]}
    client.publish(__import__('loopin_agent').access.catalogue.catalogue)
    body = sent[-1]
    assert {'key': 'oee', 'name': 'OEE', 'description': '', 'requires': ['finishing']} in body['features']
    assert body['settings'][0]['default'] == 'standard'
    assert {'code': 'close.finishing', 'name': 'Fill in finishing', 'description': '', 'feature': 'finishing'} in body['permissions']


def test_requires_feature_refuses_no_key_and_an_unknown_one():
    with pytest.raises(ValueError):
        requires_feature()
    with pytest.raises(ValueError):
        requires_feature('nope')
