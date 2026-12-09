"""Helpers for an agent's own tests."""
from contextlib import contextmanager
from unittest.mock import patch

from .client import Access, AccessClient, AccessRefused


@contextmanager
def stub_access(permissions=(), refusal=None, requestable=(), grants=(), features=(), settings=None, **overrides):
    """Make the agent behave as if every request came from a user holding `permissions`, with no service
    needed. Use it as `with stub_access([...]):` or as a decorator on a test. Pass `refusal=AccessRefused(...)`
    to make the service refuse instead. `requestable` are codes the user may ask for, and `grants` codes with an
    approved temporary grant: spending one always works and giving it back does nothing. `features` are the company's
    features in effect and `settings` its settings. `user`, `company`, `role`, `is_company_admin` and `expires_at` can be
    overridden."""
    access = Access(
        user=overrides.get('user', {'id': 'u1', 'username': 'tester', 'display_name': 'Tester'}),
        company=overrides.get('company', {'id': 'c1', 'slug': 'acme', 'name': 'Acme'}),
        role=overrides.get('role', {'id': 'r1', 'name': 'Tester'}),
        permissions=frozenset(permissions),
        is_company_admin=overrides.get('is_company_admin', False),
        expires_at=overrides.get('expires_at', 9999999999),
        requestable=frozenset(requestable),
        grants={code: {'id': f'grant-{code}', 'expires_at': 9999999999, 'uses_left': 1} for code in grants},
        features=frozenset(features), settings=dict(settings or {}))

    def get_access(self, token):
        if refusal:
            raise refusal
        return access

    def consume(self, token, code):
        if code not in access.grants:
            raise AccessRefused(409, 'no_grant', 'The user has no active grant for that permission.')
        return {**access.grants[code], 'permission': code}

    with patch.object(AccessClient, 'get_access', get_access), patch.object(AccessClient, 'consume', consume), \
            patch.object(AccessClient, 'release', lambda self, token, grant_id: {}):
        yield access
