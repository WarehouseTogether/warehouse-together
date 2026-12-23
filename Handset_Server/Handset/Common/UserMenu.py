import aiohttp
from Handset_Server.diagnostic_http import handset_session
import re

from runtime_config import APP_BASE_URL


def _build_leaf_label(path_parts, process):
    display_name = (process.get('display_name') or process.get('name') or "").strip()
    final_segment = (path_parts[-1] if path_parts else "").strip()

    if not final_segment:
        return display_name or "Process"

    prefix_match = re.match(r'^(\d+\.)\s*(.*)$', final_segment)
    if not prefix_match:
        return display_name or final_segment

    prefix, segment_label = prefix_match.groups()
    if display_name and re.match(r'^\d+\.\s*', display_name):
        return display_name
    if display_name and display_name != segment_label:
        return f"{prefix} {display_name}"
    return final_segment


async def fetch_user_processes(handset_id):
    url = f"{APP_BASE_URL}/handset/user/self/process-installs"
    timeout = aiohttp.ClientTimeout(total=30)
    async with handset_session(timeout=timeout) as session:
        async with session.get(url, headers={"X-Handset-Token": handset_id}) as response:
            if response.status != 200:
                raise ValueError(f"Unable to load handset processes (HTTP {response.status})")
            data = await response.json()
            if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
                raise ValueError("Unexpected handset process list")
            return data


async def user_menu(client):
    handset_id = client.handset_token
    processes = await fetch_user_processes(handset_id)

    if not processes:
        await client.alert("No processes available", severity="info")
        return

    menu_level = 0
    directory_so_far = ""

    while True:
        menu_options = []
        folder_names = set()
        process_items = []  # Store tuples of (display_name, process) for leaf items

        # Extract folders and processes at the current menu level
        for process in processes:
            path = process.get('menu_path') or ""
            if path.startswith(directory_so_far):
                path_parts = [p for p in path.split('/') if p]

                # If there are more parts to the path than our current level, it's a folder
                if menu_level < len(path_parts):
                    # It's a folder or a deeper path
                    current_level = path_parts[menu_level]

                    # Check if this is actually the last part of the path
                    if menu_level == len(path_parts) - 1:
                        # This is a leaf node. We should show the PROCESS NAME
                        # so that multiple processes can exist at the same path.
                        process_items.append((_build_leaf_label(path_parts, process), process))
                    else:
                        # This is a folder
                        folder_names.add(current_level)
                else:
                    # Fallback for processes with no path or path shorter than current level
                    process_items.append((process.get('display_name') or process.get('name') or "Process", process))

        # Build menu: folders first (unique), then processes
        # If there are duplicate process names, make them unique by appending (1), (2), etc.
        sorted_processes = sorted(process_items, key=lambda x: x[0])
        process_lookup = {}
        used_names = set(folder_names) | {'back'}
        for display_name, process in sorted_processes:
            unique_name = display_name
            suffix = 0
            while unique_name in used_names or unique_name.lower() == 'back':
                suffix += 1
                unique_name = f"{display_name} ({suffix})"
            used_names.add(unique_name)
            process_lookup[unique_name] = process

        menu_options = sorted(list(folder_names)) + list(process_lookup.keys())

        # Add "back" option if not at the root
        if menu_level > 0:
            menu_options.append("back")

        title = "Select item" if directory_so_far == "" else f"Select item (in: {directory_so_far})"
        selected_option = await client.handset_input(title, type="buttons", options=menu_options)

        if selected_option == "back" and menu_level > 0:
            # Go up one level
            menu_level -= 1
            # Go up one level by removing last directory
            directory_so_far = directory_so_far.rstrip('/')  # Remove trailing slash
            directory_so_far = directory_so_far[: directory_so_far.rfind('/') + 1] if '/' in directory_so_far else ""
        elif selected_option in process_lookup:
            return process_lookup[selected_option]
        elif selected_option in folder_names:
            directory_so_far += selected_option + "/"
            menu_level += 1
        else:
            await client.alert("Please select an available menu option")
