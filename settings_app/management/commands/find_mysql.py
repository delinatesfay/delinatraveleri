from django.core.management.base import BaseCommand
from settings_app.mysql_finder import print_mysql_locations

class Command(BaseCommand):
    help = 'Find MySQL installations on this system'

    def handle(self, *args, **options):
        print_mysql_locations()
