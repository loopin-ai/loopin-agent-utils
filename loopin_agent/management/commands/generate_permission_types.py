from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from loopin_agent.access.catalogue import catalogue


class Command(BaseCommand):
    help = "Write this agent's permission codes as TypeScript constants, for its frontend."
    # The system check that this file is current (E002) would otherwise stop the command that brings it up to date.
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument('--output', help='File to write (UTF-8). Default: the types_file setting; without that, stdout.')

    def handle(self, *args, output=None, **options):
        if not catalogue.permissions:
            raise CommandError(f'No permissions are registered: is {settings.LOOPIN_AGENT["PERMISSIONS"]} the right module?')
        try:
            text = catalogue.typescript()
        except ValueError as e:
            raise CommandError(str(e))
        output = output or settings.LOOPIN_AGENT['TYPES_FILE']
        if output:
            with open(output, 'w', encoding='utf-8', newline='\n') as f:
                f.write(text)
            self.stdout.write(f'Wrote {len(catalogue.permissions)} permission codes to {output}')
        else:
            self.stdout.write(text, ending='')
