from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from loopin_agent.access.catalogue import catalogue
from loopin_agent.access.client import AccessClient, PublishError


class Command(BaseCommand):
    help = "Publish this agent's permission catalogue to the access service."

    def handle(self, *args, **options):
        conf = settings.LOOPIN_AGENT
        if not (conf['URL'] and conf['AGENT_KEY']):
            raise CommandError('ACCESS_URL and ACCESS_AGENT_KEY must be set.')
        if not catalogue.permissions:
            raise CommandError(f'No permissions are registered: is {conf["PERMISSIONS"]} the right module?')
        try:
            result = AccessClient(conf['URL'], conf['AGENT_KEY']).publish(catalogue.permissions)
        except PublishError as e:
            raise CommandError(str(e))
        for action, codes in result.items():
            self.stdout.write(f'{action}: {", ".join(codes) if codes else "none"}')
