"""Startup checks: every route under the protected prefixes declares what it needs."""
from django.conf import settings
from django.core.checks import Error, Warning, register
from django.urls import URLResolver, get_resolver

from .catalogue import Rule, catalogue

METHODS = ('get', 'post', 'put', 'patch', 'delete')


def routes(patterns, prefix=''):
    for pattern in patterns:
        route = prefix + str(pattern.pattern).lstrip('^').rstrip('$')  # a re_path's anchors
        if isinstance(pattern, URLResolver):
            yield from routes(pattern.url_patterns, route)
        else:
            yield '/' + route, pattern.callback


@register()
def routes_declare_permissions(app_configs, **kwargs):
    prefixes = tuple(settings.LOOPIN_AGENT['PREFIXES'])
    problems, used = [], set()
    for route, view in routes(get_resolver().url_patterns):
        if not route.startswith(prefixes):
            continue
        cls = getattr(view, 'cls', None)
        methods = ['get'] if cls is None else list(getattr(view, 'actions', None) or [m for m in METHODS if hasattr(cls, m)])
        for method in methods:
            rule = Rule.of(view, method)
            if rule is None:
                problems.append(Error(f'{method.upper()} {route} declares no permission',
                                      hint='Tag it with @requires(...), @signed_in or @public.', id='loopin_agent.E001'))
            else:
                used.update(rule.codes)
    unused = sorted(set(catalogue.permissions) - used)
    if unused:
        problems.append(Warning(f'No route uses these permissions: {", ".join(unused)}', id='loopin_agent.W001'))
    return problems
