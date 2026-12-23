import json
import re
import unittest
from pathlib import Path


CATALOG_ROOT = Path(__file__).resolve().parents[4] / "Web" / "page_system" / "catalog"


def _config(name: str):
    return json.loads((CATALOG_ROOT / "pages" / "location-locks" / f"{name}.json").read_text())


class LocationLockPageConfigTest(unittest.TestCase):
    def test_location_lock_pages_use_location_specific_names(self):
        manifest = json.loads((CATALOG_ROOT / "manifest.json").read_text())
        folder = next(entry for entry in manifest["folders"] if entry["name"] == "Location Locks")

        self.assertEqual(
            {page["name"] for page in folder["pages"]},
            {
                "edit_location_lock",
                "location_lock_detail",
                "location_lock_status",
                "release_location_lock",
                "location_locks",
            },
        )
        for page in folder["pages"]:
            self.assertNotIn("hold", page["name"].lower())
            self.assertNotIn("hold", page["alias"].lower())
            self.assertIsNone(re.search(r"\bholds?\b", json.dumps(_config(page["name"])), re.IGNORECASE))

    def test_location_lock_status_opens_boolean_location_lock_form(self):
        status = _config("location_lock_status")
        lock_button = status["elements"]["table"]["buttons"]["btn_lock_location"]
        self.assertEqual(lock_button["link"]["link_page"], "lock_location")
        self.assertEqual(
            set(status["elements"]["table"]["columns"]),
            {
                "location_id",
                "location_lock_status",
                "in_lock",
                "out_lock",
                "reason_code",
                "location_lock_comment",
                "location_lock_created_at",
            },
        )

        lock_form = json.loads(
            (CATALOG_ROOT / "pages" / "locations" / "lock_location.json").read_text()
        )
        fields = {field.get("name"): field for field in lock_form["form_structure"]}
        self.assertEqual(fields["in_lock"]["type"], "checkbox")
        self.assertEqual(fields["out_lock"]["type"], "checkbox")
        self.assertNotIn("lock_status", fields)

        action = fields["button_add_lock"]["action"]["request"]
        self.assertEqual(action["url"], "/api/location-locks")
        self.assertIn("in_lock", action["json_mapping"])
        self.assertIn("out_lock", action["json_mapping"])

    def test_location_lock_page_links_use_renamed_routes(self):
        detail = _config("location_lock_detail")
        self.assertEqual(
            detail["elements"]["table"]["buttons"]["release_location_lock"]["link"]["link_page"],
            "release_location_lock",
        )

        locks = _config("location_locks")
        buttons = locks["elements"]["table"]["buttons"]
        self.assertEqual(
            buttons["open_location_lock_details"]["link"]["link_page"],
            "location_lock_detail",
        )
        self.assertEqual(
            buttons["release_location_lock"]["link"]["link_page"],
            "release_location_lock",
        )

        release = _config("release_location_lock")
        release_button = next(
            field for field in release["form_structure"] if field.get("name") == "button_release"
        )
        self.assertEqual(
            release_button["action"]["on_success"]["navigate"]["page"],
            "location_locks",
        )


if __name__ == "__main__":
    unittest.main()
