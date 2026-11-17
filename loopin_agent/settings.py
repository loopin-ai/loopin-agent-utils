"""One call at the bottom of an agent's settings.py plugs the kit in."""
import os
from pathlib import Path


def configure(settings, permissions, prefixes=('/api/',), types_file=None):
    """Add the app and the access and audit middleware to an agent's settings (pass `globals()`).

    permissions  the module with the agent's catalogue, such as 'companies.permissions'
    prefixes     the URL prefixes the middleware protects
    types_file   where the agent's frontend keeps its generated permission constants, relative to BASE_DIR
                 (`generate_permission_types` writes it and `manage.py check` fails if it is out of date)

    ACCESS_URL and ACCESS_AGENT_KEY (which also says which agent this is) come from the environment.
    """
    settings['INSTALLED_APPS'] = [*settings.get('INSTALLED_APPS', []), 'loopin_agent']
    settings['MIDDLEWARE'] = [*settings.get('MIDDLEWARE', []), 'loopin_agent.access.middleware.AccessMiddleware',
                              'loopin_agent.audit.AuditMiddleware']
    settings['LOOPIN_AGENT'] = {
        'PERMISSIONS': permissions,
        'PREFIXES': list(prefixes),
        'TYPES_FILE': str((Path(settings['BASE_DIR']) / types_file).resolve()) if types_file else None,
        'URL': os.environ.get('ACCESS_URL', ''),
        'AGENT_KEY': os.environ.get('ACCESS_AGENT_KEY', ''),
    }
