import uuid

from django.db import models
from django.test import SimpleTestCase

from .models import BaseModel


class BaseModelFieldTests(SimpleTestCase):
    def test_id_is_uuid_field(self):
        field = BaseModel._meta.get_field("id")
        self.assertIsInstance(field, models.UUIDField)

    def test_id_defaults_to_uuid4(self):
        field = BaseModel._meta.get_field("id")
        self.assertEqual(field.default, uuid.uuid4)

    def test_id_is_not_editable(self):
        field = BaseModel._meta.get_field("id")
        self.assertFalse(field.editable)

    def test_created_at_is_auto_now_add(self):
        field = BaseModel._meta.get_field("created_at")
        self.assertTrue(field.auto_now_add)

    def test_updated_at_is_auto_now(self):
        field = BaseModel._meta.get_field("updated_at")
        self.assertTrue(field.auto_now)

    def test_is_abstract(self):
        self.assertTrue(BaseModel._meta.abstract)
