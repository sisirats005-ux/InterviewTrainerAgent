"""Persistence tests for private Supabase-compatible storage and production guards."""
from __future__ import annotations

import io
import json
import os
import uuid
import unittest
from unittest.mock import MagicMock, patch

import analytics
import object_storage
import storage
import app as app_module
from app import app, _recording_path_owned_by_user
from flask import session


S3_ENV = {
    "STORAGE_S3_ENDPOINT_URL": "https://example.supabase.co/storage/v1/s3",
    "STORAGE_S3_ACCESS_KEY_ID": "test-access-key",
    "STORAGE_S3_SECRET_ACCESS_KEY": "test-secret-key",
    "STORAGE_S3_BUCKET": "private-test-bucket",
    "STORAGE_S3_REGION": "ap-southeast-1",
}


class SupabaseStorageTests(unittest.TestCase):
    def test_s3_put_get_delete_uses_path_style_sigv4(self):
        client = MagicMock()
        client.get_object.return_value = {
            "Body": io.BytesIO(b'{"private":true}'),
            "ContentType": "application/json",
        }
        with patch.dict(os.environ, S3_ENV), patch("boto3.client", return_value=client) as factory:
            uri = object_storage.put(
                "users/test-user/sessions/report.json",
                b'{"private":true}',
                "application/json",
            )
            content, content_type = object_storage.get(uri)
            object_storage.delete(uri)

        self.assertEqual(uri, "s3:users/test-user/sessions/report.json")
        self.assertEqual(content, b'{"private":true}')
        self.assertEqual(content_type, "application/json")
        self.assertEqual(factory.call_count, 3)
        kwargs = factory.call_args.kwargs
        self.assertEqual(kwargs["endpoint_url"], S3_ENV["STORAGE_S3_ENDPOINT_URL"])
        self.assertEqual(kwargs["region_name"], "ap-southeast-1")
        self.assertEqual(kwargs["config"].signature_version, "s3v4")
        self.assertEqual(kwargs["config"].s3["addressing_style"], "path")
        client.put_object.assert_called_once_with(
            Bucket="private-test-bucket",
            Key="users/test-user/sessions/report.json",
            Body=b'{"private":true}',
            ContentType="application/json",
            Metadata={"private": "true"},
        )
        client.delete_object.assert_called_once_with(
            Bucket="private-test-bucket",
            Key="users/test-user/sessions/report.json",
        )

    def test_report_and_analytics_objects_are_scoped_by_account(self):
        objects = {}

        def put(key, content, content_type="application/octet-stream"):
            objects[key] = bytes(content)
            return "s3:" + key

        def get(uri):
            key = uri[3:]
            if key not in objects:
                raise FileNotFoundError(key)
            return objects[key], "application/json"

        with patch("app.object_storage_configured", return_value=True), \
             patch("app.object_storage_put", side_effect=put), \
             patch("app.object_storage_get", side_effect=get), \
             patch("app.object_storage_uri_for_key", side_effect=lambda key: "s3:" + key), \
             patch("analytics.object_storage_configured", return_value=True), \
             patch("analytics.object_storage_put", side_effect=put), \
             patch("analytics.object_storage_get", side_effect=get), \
             patch("analytics.uri_for_key", side_effect=lambda key: "s3:" + key):
            with app.test_request_context("/"):
                session["user_id"] = "account-one"
                app_module.save_session_data("report-1", {"answer": "private"})
                self.assertEqual(app_module.load_session_data("report-1"), {"answer": "private"})
                analytics.record_session(
                    "session-1", "Candidate", "Engineer", "Example", 80, 75, None,
                    ["Python"], ["Docker"], {"technical": 75}, owner_id="account-one",
                )
                self.assertEqual(analytics.get_dashboard_data("account-one")["total_sessions"], 1)

                session["user_id"] = "account-two"
                self.assertEqual(app_module.load_session_data("report-1"), {})
                self.assertEqual(analytics.get_dashboard_data("account-two")["total_sessions"], 0)

        self.assertIn("users/account-one/sessions/report-1.json", objects)
        self.assertIn("users/account-one/analytics.json", objects)
        self.assertNotIn("users/account-two/analytics.json", objects)

    def test_production_report_storage_refuses_ephemeral_fallback(self):
        with app.test_request_context("/"):
            session["user_id"] = "account-one"
            with patch("app.object_storage_configured", return_value=False), \
                 patch("app.production_environment", return_value=True):
                with self.assertRaises(object_storage.PersistentStorageError):
                    app_module.save_session_data("report-1", {"answer": "private"})
                with self.assertRaises(object_storage.PersistentStorageError):
                    app_module.load_session_data("report-1")

    def test_production_analytics_refuses_ephemeral_fallback(self):
        with patch("analytics.object_storage_configured", return_value=False), \
             patch("analytics.production_environment", return_value=True):
            with self.assertRaises(object_storage.PersistentStorageError):
                analytics.record_session(
                    "session-1", "Candidate", "Engineer", "Example", 80, 75, None,
                    [], [], {}, owner_id="account-one",
                )

    def test_production_recording_upload_refuses_ephemeral_fallback(self):
        from app import upload_video_recording

        payload = b"\x1a\x45\xdf\xa3" + b"video-data"
        with app.test_request_context(
            "/video-interview/recording",
            method="POST",
            data={
                "consent": "yes",
                "recording": (io.BytesIO(payload), "answer.webm", "video/webm"),
            },
            content_type="multipart/form-data",
        ):
            session["user_id"] = "account-one"
            with patch("app._video_state", return_value=("video-id", {"recordings": {}})), \
                 patch("app.object_storage_configured", return_value=False), \
                 patch("app.production_environment", return_value=True):
                with self.assertRaises(object_storage.PersistentStorageError):
                    upload_video_recording()

    def test_recording_uri_must_belong_to_requesting_account(self):
        self.assertTrue(_recording_path_owned_by_user(
            "s3:recordings/account-one/answer.webm", "account-one"
        ))
        self.assertFalse(_recording_path_owned_by_user(
            "s3:recordings/account-one/answer.webm", "account-two"
        ))
        self.assertFalse(_recording_path_owned_by_user(
            "s3:recordings/account-one-extra/answer.webm", "account-one"
        ))

    def test_database_connection_check_executes_query_and_initializes_schema(self):
        connection = MagicMock()
        context = MagicMock()
        context.__enter__.return_value = connection
        with patch("storage.engine.connect", return_value=context), \
             patch("storage.init_db") as initialize:
            storage.check_database_connection()
        connection.execute.assert_called_once()
        initialize.assert_called_once_with()
        with patch("storage.DATABASE_URL", "sqlite:///not-production.db"):
            with self.assertRaises(RuntimeError):
                storage.check_database_connection(require_postgres=True)

    def test_live_supabase_s3_smoke(self):
        if not all(os.getenv(name) for name in object_storage._S3_REQUIRED):
            self.skipTest("Supabase S3 credentials are not configured.")
        key = f"users/storage-smoke/{uuid.uuid4().hex}.json"
        uri = object_storage.put(key, b'{"smoke":true}', "application/json")
        try:
            content, content_type = object_storage.get(uri)
            self.assertEqual(json.loads(content), {"smoke": True})
            self.assertEqual(content_type, "application/json")
        finally:
            object_storage.delete(uri)
        with self.assertRaises(FileNotFoundError):
            object_storage.get(uri)

    def test_live_postgresql_smoke(self):
        if not storage.DATABASE_URL.startswith(("postgresql://", "postgresql+")):
            self.skipTest("Supabase PostgreSQL DATABASE_URL is not configured.")
        storage.check_database_connection(require_postgres=True)


if __name__ == "__main__":
    unittest.main()
