import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from flask import Flask, g
from flask_smorest import Api

from Web.api import containers as service



def authenticated_integration():
    """These routing tests exercise domain behavior as an authorized integration."""
    g.api_key_name = "test-integration"
    g.audit_actor = {}
    return True

class ContainerAttachmentApiTest(unittest.TestCase):
    def test_metadata_patch_rejects_attachment_when_colocation_validation_fails(self):
        app = Flask(__name__)
        app.config.update(TESTING=True, API_TITLE="Containers", API_VERSION="v1", OPENAPI_VERSION="3.0.2")
        Api(app).register_blueprint(service.blp)
        child = SimpleNamespace(id="CHILD", parent_container_id=None)
        parent = SimpleNamespace(id="PARENT", parent_container_id=None)
        query = MagicMock()
        query.get.side_effect = lambda container_id: {"CHILD": child, "PARENT": parent}[container_id]
        session = MagicMock()
        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            service, "Containers", SimpleNamespace(query=query)
        ), patch.object(service, "detect_cycle", return_value=False), patch.object(
            service, "assert_container_not_loaded_on_journey"
        ), patch.object(service.db, "session", session), patch.object(
            service, "assert_container_attachment_colocated", side_effect=ValueError("Containers must be in the same location")
        ) as colocated:
            response = app.test_client().patch("/api/containers/CHILD", json={"parent_container_id": "PARENT"})
        self.assertEqual(response.status_code, 422)
        self.assertIn("same location", response.get_json()["errors"]["parent_container_id"])
        self.assertIsNone(child.parent_container_id)
        session.commit.assert_not_called()
        colocated.assert_called_once_with(session, "CHILD", "PARENT")
