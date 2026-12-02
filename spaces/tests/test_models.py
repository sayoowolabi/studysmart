from django.contrib.auth import get_user_model
from django.contrib.gis.geos import MultiPolygon, Point, Polygon
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from spaces.models import AdministrativeArea, FACILITY_FIELDS, StudySpace


def make_space(**overrides):
    values = {
        "name": "Fictional Test Space", "space_type": "cafe",
        "location": Point(-6.26, 53.35, srid=4326),
    }
    values.update(overrides)
    return StudySpace(**values)


class StudySpaceModelTests(TestCase):
    def test_both_categories_and_three_facility_states(self):
        for category in ("library", "cafe"):
            for value in (True, False, None):
                space = make_space(space_type=category, **dict.fromkeys(FACILITY_FIELDS, value))
                space.full_clean()
                space.save()
                space.refresh_from_db()
                for field in FACILITY_FIELDS:
                    self.assertIs(getattr(space, field), value)

    def test_bad_required_values_and_coordinates(self):
        for overrides in (
            {"name": " "}, {"space_type": "university"}, {"location": None},
            {"source_id": ""}, {"source_dataset": ""},
            {"location": Point(181, 53, srid=4326)},
            {"location": Point(-6, 91, srid=4326)},
            {"location": Point(float("inf"), 53, srid=4326)},
            {"location": Point(float("nan"), 53, srid=4326)},
            {"location": Point(-6, 53, 2, srid=4326)},
            {"source_attributes": []},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValidationError):
                make_space(**overrides).full_clean()

    def test_database_constraints_prevent_duplicate_sources_and_invalid_types(self):
        make_space(source_dataset="fixture", source_id="1").save()
        for values in (
            {"source_dataset": "fixture", "source_id": "1"},
            {"space_type": "invalid"},
        ):
            with self.subTest(values=values), transaction.atomic(), self.assertRaises(IntegrityError):
                make_space(**values).save()


class AreaModelTests(TestCase):
    def test_invalid_and_empty_boundaries_are_rejected(self):
        bowtie = Polygon(((-6.4, 53.2), (-6.1, 53.4), (-6.4, 53.4), (-6.1, 53.2), (-6.4, 53.2)))
        for boundary in (MultiPolygon(bowtie, srid=4326), MultiPolygon(srid=4326)):
            with self.subTest(boundary=boundary), self.assertRaises(ValidationError):
                AdministrativeArea(name="Fictional Area", boundary=boundary).full_clean()


class AdminTests(TestCase):
    def test_admin_pages_require_login_and_model_permissions(self):
        url = reverse("admin:spaces_studyspace_changelist")
        self.assertEqual(self.client.get(url).status_code, 302)
        user = get_user_model().objects.create_user(username="fixture-staff", is_staff=True)
        self.client.force_login(user)
        self.assertEqual(self.client.get(url).status_code, 403)
