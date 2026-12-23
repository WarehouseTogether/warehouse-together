from typing import Dict, Any, List
from flask_security import current_user
from Web.database import db
from Web.models import PageFolders, Pages, Role
from Web.page_system.access import user_has_access_to_page

PAGE_MANAGER_PAGE = "admin_page_manager"


class menu:
    """Menu builder for React GUI."""

    def build_gui_menu(self) -> Dict[str, Any]:
        """Build the combined menu JSON for React GUI with proper weight sorting."""

        # Get dynamic menu as array (already sorted by weight)
        dynamic_menu = self._build_dynamic_menu_array()
        dynamic_menu_tree = self._build_dynamic_menu_tree(dynamic_menu)

        # Build static menu items
        static_items = self._build_static_menu_items(dynamic_menu)

        return {
            "dynamic_menu": dynamic_menu,
            "dynamic_menu_tree": dynamic_menu_tree,
            "static_menu": static_items
        }

    def _get_folders_and_pages(self) -> List[tuple]:
        """Shared logic to get folders and their accessible pages."""
        folders_with_pages = []

        # Query folders in weight order
        if current_user.has_role("admin"):
            page_folders = db.session.query(PageFolders).order_by(PageFolders.weight).all()
        else:
            page_folders = (
                db.session.query(PageFolders)
                .join(Pages, PageFolders.id == Pages.folder_id)
                .filter(Pages.active == True)
                .order_by(PageFolders.weight)
                .all()
            )

        for folder in page_folders:
            # Query pages within the folder, sorted by weight
            if current_user.has_role("admin"):
                # Revert: Admins also respect visible_on_menu to keep the menu consistent
                pages = (
                    db.session.query(Pages)
                    .filter_by(folder_id=folder.id)
                    .filter(Pages.active == True)
                    .filter(Pages.visible_on_menu == True)
                    .order_by(Pages.weight)
                    .all()
                )
            else:
                user_role_ids = [role.id for role in current_user.roles]
                pages = (
                    db.session.query(Pages)
                    .join(Pages.roles)
                    .filter(Pages.folder_id == folder.id)
                    .filter(Pages.active == True)
                    .filter(Pages.visible_on_menu == True)
                    .filter(Role.id.in_(user_role_ids))
                    .order_by(Pages.weight)
                    .all()
                )

            pages = [page for page in pages if user_has_access_to_page(page)]
            # Only include folders with accessible pages
            if pages:
                folders_with_pages.append((folder, pages))

        return folders_with_pages

    def _build_dynamic_menu_array(self) -> List[Dict[str, Any]]:
        """Build dynamic menu as array with folder weights for React."""
        folders = []
        folders_with_pages = self._get_folders_and_pages()

        for folder, pages in folders_with_pages:
            folder_data = {
                "id": folder.id,
                "name": folder.name,
                "icon": folder.icon,
                "weight": folder.weight,
                "parent_id": folder.parent_id,
                "pages": [
                    {
                        "id": page.id,
                        "name": page.name,
                        "weight": page.weight,
                        "alias": page.alias,
                    }
                    for page in pages
                ],
            }
            folders.append(folder_data)

        return folders

    def _build_dynamic_menu_tree(self, flat_menu: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Build a nested folder tree while keeping the existing flat menu contract."""
        if not flat_menu:
            return []

        all_folders = db.session.query(PageFolders).order_by(PageFolders.weight, PageFolders.name).all()
        folders_by_id = {folder.id: folder for folder in all_folders}
        visible_folder_ids = {folder_data["id"] for folder_data in flat_menu}
        pages_by_folder_id = {folder_data["id"]: folder_data["pages"] for folder_data in flat_menu}

        # Include ancestors for folders that have visible pages so parent branches render.
        folder_ids_to_render = set(visible_folder_ids)
        for folder_id in list(visible_folder_ids):
            seen = set()
            parent_id = folders_by_id.get(folder_id).parent_id if folder_id in folders_by_id else None
            while parent_id and parent_id not in seen:
                seen.add(parent_id)
                folder_ids_to_render.add(parent_id)
                parent = folders_by_id.get(parent_id)
                parent_id = parent.parent_id if parent else None

        nodes = {}
        for folder_id in folder_ids_to_render:
            folder = folders_by_id.get(folder_id)
            if not folder:
                continue
            nodes[folder_id] = {
                "id": folder.id,
                "name": folder.name,
                "icon": folder.icon,
                "weight": folder.weight,
                "parent_id": folder.parent_id,
                "pages": pages_by_folder_id.get(folder.id, []),
                "children": [],
            }

        roots = []
        for node in sorted(nodes.values(), key=lambda item: (item.get("weight") or 0, item.get("name") or "")):
            parent_id = node.get("parent_id")
            parent_node = nodes.get(parent_id)
            if parent_node:
                parent_node["children"].append(node)
            else:
                roots.append(node)

        return roots

    @staticmethod
    def _build_static_menu_items(dynamic_menu: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Fixed menu items: only a way back to the Page Manager.

        Admin screens are ordinary pages in ordinary folders. If the Page
        Manager's own page is hidden, moved off the menu or not synced yet, an
        admin still needs a link to it to put the menu right.
        """
        if not current_user.has_role("admin"):
            return []
        if any(page["name"] == PAGE_MANAGER_PAGE for folder in dynamic_menu for page in folder["pages"]):
            return []
        return [{"id": "admin/pages", "name": "Page Manager", "icon": "layout-dashboard", "url": "#/admin/pages"}]
