"""Load the sample warehouse into a new database: python -m deployment.demo"""

import sys


def main() -> None:
    from Web.config import DEMO_MODE

    if not DEMO_MODE:
        sys.exit("Set WT_DEMO_MODE=1 to load sample data. Never set it on a working warehouse.")
    from deployment.demo.seed import seed
    from Web.app import app

    # The web server allocates in a background thread, which would compete with this script for the same rows.
    app.config["ALLOCATION_OPPORTUNITY_DISPATCH"] = "off"
    with app.app_context():
        for name, count in seed().items():
            print(f"{name}: {count}")


if __name__ == "__main__":
    main()
