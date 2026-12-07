# AI assistance: this file was partly written with Claude.
from django.core.management.base import BaseCommand
from django.utils import timezone

from social.models import StudySession


class Command(BaseCommand):
    help = "Deletes expired study sessions, with their members and locations."

    def handle(self, *args, **options):
        expired = StudySession.objects.filter(expires_at__lte=timezone.now())
        count = expired.count()
        expired.delete()
        self.stdout.write(f"Expired study sessions deleted: {count}")
