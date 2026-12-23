import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask

from Web.gui import main as gui_main


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"


class NeoAssetLoadingTest(unittest.TestCase):
    def test_production_entry_module_has_one_canonical_url(self):
        app = Flask(
            __name__,
            root_path=str(WEB_ROOT),
            template_folder="templates",
            static_folder="static",
        )

        with (
            app.test_request_context("/ui"),
            patch.dict("os.environ", {"NEO_DEV": "0"}),
            patch("os.path.exists", return_value=True),
        ):
            html = gui_main.ui_app()

        self.assertEqual(html.count('src="/static/neo/assets/index.js"'), 1)
        self.assertNotIn('index.js?v=', html)
        self.assertNotIn('asset_version', html)


if __name__ == "__main__":
    unittest.main()
