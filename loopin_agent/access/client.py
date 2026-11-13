"""Asks the access service what a user may do in this agent, and remembers the answer briefly."""
import hashlib
import logging
import time
from dataclasses import dataclass

import requests
from django.core.cache import cache

logger = logging.getLogger(__name__)


class AccessRefused(Exception):
    """The service refused the person: an HTTP status, a short code and a message to show."""

    def __init__(self, status, code, detail):
        super().__init__(detail)
        self.status, self.code, self.detail = status, code, detail


class AccessUnavailable(Exception):
    """The service could not answer: it was unreachable, failed, or rejected this agent's key."""


@dataclass(frozen=True)
class Access:
    user: dict
    company: dict
    role: dict
    permissions: frozenset
    is_company_admin: bool
    expires_at: int


class AccessClient:
    """Answers are kept in Django's cache (so in memory per process, unless CACHES says otherwise), under a
    hash of the token, for the shorter of `cache_seconds` and the token's expiry. Refusals are not kept."""

    def __init__(self, url, agent_key, cache_seconds=60, session=None):
        self.url = url.rstrip('/')
        self.agent_key = agent_key
        self.cache_seconds = cache_seconds
        self.session = session or requests.Session()

    def get_access(self, token):
        """Return the user's Access for this agent, from the cache or the service."""
        if not (self.url and self.agent_key):
            logger.error('The access service is not set up: ACCESS_URL and ACCESS_AGENT_KEY must be set')
            raise AccessUnavailable('The access service is not set up for this agent.')
        key = 'loopin_access:' + hashlib.sha256(token.encode()).hexdigest()
        access = cache.get(key)
        if access:
            return access

        try:
            response = self._request(token)
        except requests.RequestException as e:
            logger.warning('The access service could not be reached: %s', e)
            raise AccessUnavailable('The access service could not be reached.') from e
        try:
            body = response.json()
        except ValueError:
            body = None
        body = body if isinstance(body, dict) else {}

        if response.status_code == 200:
            try:
                access = Access(user=body['user'], company=body['company'], role=body['role'],
                                permissions=frozenset(body['permissions']),
                                is_company_admin=body['is_company_admin'], expires_at=int(body['expires_at']))
            except (KeyError, TypeError, ValueError):
                logger.error('The access service answered 200 with a body that is not an access answer')
                raise AccessUnavailable('The access service gave an unexpected answer.')
            seconds = int(min(self.cache_seconds, access.expires_at - time.time()))
            if seconds > 0:
                cache.set(key, access, seconds)
            return access
        if body.get('code') == 'invalid_agent_key':
            logger.error('The access service rejected this agent\'s key (ACCESS_AGENT_KEY)')
        elif response.status_code in (401, 403):
            raise AccessRefused(response.status_code, body.get('code', 'refused'), body.get('detail', 'Refused.'))
        else:
            logger.warning('The access service answered %s', response.status_code)
        raise AccessUnavailable(f'The access service answered {response.status_code}.')

    def _request(self, token):
        # Connection failures fail fast, so they get one retry; a slow answer does not, or it would hold a thread twice as long.
        for attempt in (1, 2):
            try:
                return self.session.get(f'{self.url}/api/v1/access', timeout=(2, 3), headers={
                    'Authorization': f'Bearer {token}', 'X-Agent-Key': self.agent_key})
            except requests.ConnectionError:
                if attempt == 2:
                    raise
