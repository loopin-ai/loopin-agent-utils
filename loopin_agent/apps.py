from importlib import import_module

from django.apps import AppConfig
from django.conf import settings


class LoopinAgentConfig(AppConfig):
    name = 'loopin_agent'

    def ready(self):
        from .access import checks  # noqa: F401  registers the startup checks
        from .audit import audit
        # Importing the agent's catalogue registers its permissions, for the web server and commands alike.
        import_module(settings.LOOPIN_AGENT['PERMISSIONS'])
        audit.connect()  # the agent's models are all loaded by now, so `@audited` has marked them
