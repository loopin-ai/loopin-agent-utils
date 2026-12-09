"""Asks the access service what a user may do in this agent, and remembers the answer briefly."""
import hashlib
import logging
import time
from dataclasses import dataclass, field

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


class PublishError(Exception):
    """The permission catalogue could not be published."""


@dataclass(frozen=True)
class Access:
    user: dict
    company: dict
    role: dict
    permissions: frozenset
    is_company_admin: bool
    expires_at: int
    requestable: frozenset
    grants: dict
    # The company's features in effect and its settings; empty from a service older than features.
    features: frozenset = frozenset()
    settings: dict = field(default_factory=dict)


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
        key = self._key(token)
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
                                is_company_admin=body['is_company_admin'], expires_at=int(body['expires_at']),
                                requestable=frozenset(body['requestable']), grants=body['grants'],
                                features=frozenset(body.get('features', ())), settings=dict(body.get('settings', {})))
            except (KeyError, TypeError, ValueError):
                logger.error('The access service answered 200 with a body that is not an access answer')
                raise AccessUnavailable('The access service gave an unexpected answer.')
            seconds = int(min(self.cache_seconds, access.expires_at - time.time()))
            if seconds > 0:
                cache.set(key, access, seconds)
            return access
        self._fail(response.status_code, body)

    def consume(self, token, code):
        """Spend one use of the user's grant for `code`. Returns {id, expires_at, uses_left, permission}, or
        raises AccessRefused (409 `no_grant` if there is nothing to spend). Never retried: a repeat could spend twice."""
        return self._post('access/consume', token, {'permission': code})

    def release(self, token, grant_id):
        """Give back a use spent by `consume`, when the action failed. Never retried: a repeat could give two back."""
        return self._post('access/release', token, {'id': grant_id})

    def publish(self, catalogue):
        """Send the agent's catalogue to the access service and return its summary: the codes it created, updated,
        reactivated and disabled (and the same for features and settings). Features, settings and which feature each
        permission belongs to are sent only by an agent that registers any, so the service leaves them alone otherwise."""
        body = {'permissions': [{'code': code, 'name': name, 'description': description, **({'feature': feature} if feature else {})}
                                for code, (name, description, feature) in sorted(catalogue.permissions.items())]}
        if catalogue.features or catalogue.settings:
            body['features'] = [{'key': key, 'name': name, 'description': description, 'requires': list(requires)}
                                for key, (name, description, requires) in sorted(catalogue.features.items())]
            body['settings'] = [{'key': key, 'name': name, 'description': description, 'choices': list(choices),
                                 'default': default} for key, (name, description, choices, default) in sorted(catalogue.settings.items())]
        try:
            response = self.session.put(f'{self.url}/api/v1/agents/permissions', json=body,
                                        headers={'X-Agent-Key': self.agent_key}, timeout=10)
        except requests.RequestException as e:
            raise PublishError(f'The access service could not be reached: {e}') from e
        if response.status_code != 200:
            try:
                detail = response.json().get('detail', response.text)
            except ValueError:
                detail = response.text[:200]
            raise PublishError(f'The access service answered {response.status_code}: {detail}')
        try:
            return response.json()
        except ValueError as e:
            raise PublishError('The access service answered 200 with a body that is not JSON.') from e

    @staticmethod
    def _key(token):
        return 'loopin_access:' + hashlib.sha256(token.encode()).hexdigest()

    def _post(self, path, token, body):
        try:
            response = self.session.post(f'{self.url}/api/v1/{path}', json=body, timeout=(2, 3), headers={
                'Authorization': f'Bearer {token}', 'X-Agent-Key': self.agent_key})
        except requests.RequestException as e:
            logger.warning('The access service could not be reached: %s', e)
            raise AccessUnavailable('The access service could not be reached.') from e
        finally:
            cache.delete(self._key(token))  # the answer's grants are out of date now: the next request asks again
        try:
            answer = response.json()
        except ValueError:
            answer = None
        answer = answer if isinstance(answer, dict) else {}
        if response.status_code == 200 and answer:
            return answer
        self._fail(response.status_code, answer)

    @staticmethod
    def _fail(status, body):
        """Raise what a non-200 answer means: a refusal of the person, or the service being unavailable."""
        if body.get('code') == 'invalid_agent_key':
            logger.error('The access service rejected this agent\'s key (ACCESS_AGENT_KEY)')
        elif status in (401, 403, 409):
            raise AccessRefused(status, body.get('code', 'refused'), body.get('detail', 'Refused.'))
        else:
            logger.warning('The access service answered %s', status)
        raise AccessUnavailable(f'The access service answered {status}.')

    def _request(self, token):
        # Connection failures fail fast, so they get one retry; a slow answer does not, or it would hold a thread twice as long.
        for attempt in (1, 2):
            try:
                return self.session.get(f'{self.url}/api/v1/access', timeout=(2, 3), headers={
                    'Authorization': f'Bearer {token}', 'X-Agent-Key': self.agent_key})
            except requests.ConnectionError:
                if attempt == 2:
                    raise
