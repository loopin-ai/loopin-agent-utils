"""Helpers for an agent's own tests."""
from contextlib import contextmanager
from unittest.mock import patch

from .client import Access, AccessClient


@contextmanager
def stub_access(permissions=(), refusal=None, **overrides):
    """Make the agent behave as if every request came from a user holding `permissions`, with no service
    needed. Use it as `with stub_access([...]):` or as a decorator on a test. Pass `refusal=AccessRefused(...)`
    to make the service refuse instead; `user`, `company`, `role`, `is_company_admin` and `expires_at` can be
    overridden."""
    access = Access(
        user=overrides.get('user', {'id': 'u1', 'username': 'tester', 'display_name': 'Tester'}),
        company=overrides.get('company', {'id': 'c1', 'slug': 'acme', 'name': 'Acme'}),
        role=overrides.get('role', {'id': 'r1', 'name': 'Tester'}),
        permissions=frozenset(permissions),
        is_company_admin=overrides.get('is_company_admin', False),
        expires_at=overrides.get('expires_at', 9999999999))

    def get_access(self, token):
        if refusal:
            raise refusal
        return access

    with patch.object(AccessClient, 'get_access', get_access):
        yield access
