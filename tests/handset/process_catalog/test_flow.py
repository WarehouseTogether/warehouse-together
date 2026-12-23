from __future__ import annotations

import ast
import tempfile
import textwrap
import unittest
from pathlib import Path

from process_catalog.flow import (
    SOURCE_ROOT, TextEditError, apply_settings, discover_flows, extract_flow, replace_text, resolve_script, to_mermaid,
)


def flow_of(source: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "process.py"
        path.write_text(textwrap.dedent(source), encoding="utf-8")
        return extract_flow(path)


def edges(flow: dict, kind: str) -> set:
    return {(edge["from"], edge["to"]) for edge in flow["edges"] if edge["kind"] == kind}


class StageLoopTests(unittest.TestCase):
    SOURCE = """
        BACK = "Back"

        async def start(client, user, config):
            stage = "scan"
            while stage != "done":
                if stage == "scan":
                    code = await client.handset_input("Scan item", type="input", options=["back"])
                    if code == "back":
                        return
                    stage = "confirm"
                elif stage == "confirm":
                    answer = await client.handset_input(f"Move {code}?", type="buttons", options=["Confirm", BACK])
                    stage = "scan" if answer == BACK else "done"
                elif stage == "orphan":
                    await client.alert("never shown")
                    stage = pick_next()
    """

    def test_stages_become_nodes_and_assignments_become_edges(self) -> None:
        flow = flow_of(self.SOURCE)
        self.assertEqual(flow["style"], "stages")
        self.assertEqual(edges(flow, "entry"), {("start", "start/scan")})
        self.assertEqual(
            edges(flow, "transition"),
            {("start/scan", "start/confirm"), ("start/confirm", "start/scan"), ("start/confirm", "start/done"),
             ("start/orphan", "start/?")},
        )
        self.assertEqual(edges(flow, "exit"), {("start/scan", "start/<exit>")})

    def test_flags_dead_branches_and_treats_loop_sentinel_as_exit(self) -> None:
        nodes = {node["id"]: node for node in flow_of(self.SOURCE)["nodes"]}
        self.assertTrue(nodes["start/orphan"].get("unreachable"))
        self.assertNotIn("unreachable", nodes["start/scan"])
        self.assertEqual(nodes["start/done"]["kind"], "exit")
        self.assertEqual(nodes["start/?"]["kind"], "unknown")

    def test_screens_carry_stage_text_and_options(self) -> None:
        screens = {screen["stage"]: screen for screen in flow_of(self.SOURCE)["screens"]}
        self.assertEqual(screens["scan"]["text"]["text"], "Scan item")
        self.assertEqual(screens["scan"]["text"]["kind"], "literal")
        confirm = screens["confirm"]
        self.assertEqual(confirm["text"], {**confirm["text"], "kind": "template", "text": "Move {code}?",
                                           "placeholders": ["code"]})
        self.assertEqual(confirm["input_type"], "buttons")
        self.assertEqual(confirm["options"], ["Confirm", "Back"])
        self.assertEqual(screens["orphan"]["severity"], "error")

    def test_ordinary_comparisons_are_not_stages(self) -> None:
        flow = flow_of("""
            async def start(client, user, config):
                mode = "COUNT"
                if mode == "COUNT":
                    await client.alert("counting")
                elif mode == "CHECK":
                    await client.alert("checking")
        """)
        self.assertEqual(flow["style"], "functions")


class FunctionFlowTests(unittest.TestCase):
    def test_calls_between_prompting_functions_become_edges(self) -> None:
        flow = flow_of("""
            async def _ask(client, prompt="Scan location"):
                return await client.handset_input(prompt)

            def _quiet(value):
                return value.strip()

            async def start(client, user, config):
                message = "All done"
                location = _quiet(await _ask(client))
                await client.alert(error or "Unknown error")
                await client.alert(message, severity="info")
        """)
        self.assertEqual(flow["style"], "functions")
        self.assertEqual({node["id"] for node in flow["nodes"]}, {"_ask", "start"})
        self.assertEqual(edges(flow, "call"), {("start", "_ask")})
        texts = [screen["text"] for screen in flow["screens"]]
        self.assertEqual((texts[0]["via"], texts[0]["text"]), ("parameter", "Scan location"))
        self.assertEqual(texts[1]["kind"], "dynamic")
        self.assertEqual(texts[1]["fallback"]["text"], "Unknown error")
        self.assertEqual((texts[2]["via"], texts[2]["text"]), ("variable", "All done"))


class FoldedCallTests(unittest.TestCase):
    def test_a_stage_shows_the_screens_of_the_helper_it_calls(self) -> None:
        flow = flow_of("""
            async def _scan(client, prompt="Scan something", **kwargs):
                code = await client.handset_input(prompt, type="input", options=["back"])
                if not code:
                    await client.alert("Cannot be blank.")
                return code

            async def _wrapped(client, **kwargs):
                return await _scan(client, **kwargs)

            async def start(client, user, config):
                stage = "scan"
                while True:
                    if stage == "scan":
                        code = await _wrapped(client, prompt="Enter SKU")
                        if code == "back":
                            return
                        if code == "?":
                            await client.alert("Unknown SKU")
                        stage = "done"
                    elif stage == "done":
                        await _scan(client)
                        stage = "scan"
        """)
        screens = {screen["id"]: screen for screen in flow["screens"]}
        nodes = {node["id"]: node for node in flow["nodes"]}

        scan = [screens[identifier] for identifier in nodes["start/scan"]["screens"]]
        self.assertEqual([screen["text"].get("text") for screen in scan], ["Enter SKU", "Cannot be blank.", "Unknown SKU"])
        self.assertEqual(scan[0]["kind"], "input")
        self.assertEqual(scan[0]["origin"]["function"], "_scan")
        self.assertIn("span", scan[0]["text"])
        self.assertNotIn("origin", scan[2])

        done = [screens[identifier] for identifier in nodes["start/done"]["screens"]]
        self.assertEqual((done[0]["text"]["text"], done[0]["text"]["via"]), ("Scan something", "parameter"))
        self.assertTrue(nodes["_wrapped"].get("folded"))
        self.assertTrue(nodes["_scan"].get("folded"))
        self.assertEqual(flow["summary"]["screens"], 3)

    def test_shared_flow_text_is_marked_as_living_in_its_own_file(self) -> None:
        flow = extract_flow(resolve_script("Receive/receive_purchase_order.py"))
        screens = {screen["id"]: screen for screen in flow["screens"]}
        stage = next(node for node in flow["nodes"] if node["id"] == "start/scan_sku")
        shown = [screens[identifier] for identifier in stage["screens"]]
        self.assertEqual((shown[0]["kind"], shown[0]["origin"]["function"]), ("input", "run"))
        self.assertIn("span", shown[0]["text"])
        blank = next(screen for screen in shown if screen["text"].get("text") == "Product code cannot be blank.")
        self.assertEqual(blank["text"]["file"], "Common/Flows/scan_product.py")
        # Its span is a place in the shared file, where it can be edited.
        shared = extract_flow(SOURCE_ROOT / blank["text"]["file"])
        self.assertIn(blank["text"]["span"], [screen["text"].get("span") for screen in shared["screens"]])
        stage_node = next(node for node in flow["nodes"] if node["id"] == "start/scan_sku")
        self.assertGreater(stage_node["end_line"], stage_node["line"])
        external = next(node for node in flow["nodes"] if node["id"] == "Common/Flows/scan_product.py:call")
        self.assertTrue(external.get("folded"))


class RuntimeValueTests(unittest.TestCase):
    def test_options_built_up_in_code_are_followed(self) -> None:
        flow = flow_of("""
            BACK = "back"

            async def _scan(client, prompt="Scan", back_option="back", allow_back=True, additional_options=None):
                options = []
                if allow_back:
                    options.append(back_option)
                options.extend(additional_options or [])
                options = options or None
                return await client.handset_input(prompt, type="input", options=options)

            async def start(client, user, config, lines=()):
                stage = "scan"
                while True:
                    if stage == "scan":
                        extra = []
                        contents = f"List {config.label} contents"
                        if config.listing:
                            extra.append(contents)
                        await _scan(client, prompt="Enter SKU", additional_options=extra)
                        stage = "pick"
                    elif stage == "pick":
                        extra = ["Print label"]
                        choices = {f"Line {line.number}": line for line in lines}
                        await client.handset_input("Pick", type="select", options=list(choices) + [BACK])
                        await client.handset_input("Other", type="select", options=mystery(lines))
                        stage = "scan"
        """)
        options = {screen["text"]["text"]: screen["options"] for screen in flow["screens"] if "stage" in screen and screen["stage"]}
        self.assertEqual(options["Enter SKU"], ["back", "List {config.label} contents"])
        self.assertEqual(options["Pick"], ["Line {line.number}", "back"])
        self.assertEqual(options["Other"], ["{mystery(lines)}"])

    def test_runtime_text_reports_the_wording_it_can_use(self) -> None:
        flow = flow_of("""
            async def start(client, user, config, result=None, big=False):
                if big:
                    prompt = "Scan pallet"
                else:
                    prompt = f"Scan {config.unit}"
                await client.handset_input(prompt)
                await client.alert(result.get("message", "Unable to save"))
                await client.alert(str(result))
        """)
        prompt, with_default, unreadable = [screen["text"] for screen in flow["screens"]]
        self.assertEqual(prompt["kind"], "dynamic")
        self.assertEqual([variant["text"] for variant in prompt["variants"]], ["Scan pallet", "Scan {config.unit}"])
        self.assertEqual(prompt["fallback"]["text"], "Scan pallet")
        self.assertIn("span", prompt["variants"][1])
        self.assertEqual(with_default["fallback"]["text"], "Unable to save")
        self.assertNotIn("fallback", unreadable)


class SettingTests(unittest.TestCase):
    SOURCE = """
        def _text(value, default):
            return str(value or "").strip() or default

        async def _scan(client, prompt="Scan", allow_back=True, additional_options=None):
            options = []
            if allow_back:
                options.append("back")
            options.extend(additional_options or [])
            return await client.handset_input(prompt, type="input", options=options)

        async def start(client, user, config):
            label = _text(await config.get("label", "PO"), "PO")
            listing = await config.get("allow_listing", False)
            mode = await config.get("mode", "FULL")
            await client.title(f"Receive {label}")
            stage = "scan"
            while True:
                if stage == "scan":
                    extra = []
                    if listing:
                        extra.append(f"List {label} contents")
                    if mode == "FULL":
                        prompt = f"Scan {label.lower()} item"
                    else:
                        prompt = "Scan item"
                    await _scan(client, prompt=prompt, additional_options=extra)
                    if not listing:
                        await client.alert("Listing is off")
                    stage = "confirm"
                elif stage == "confirm":
                    await _scan(client, prompt="Confirm", allow_back=False)
                    stage = "scan"
    """

    def stage_screens(self, flow: dict, stage: str) -> list:
        screens = {screen["id"]: screen for screen in flow["screens"]}
        node = next(node for node in flow["nodes"] if node["id"] == f"start/{stage}")
        return [screens[identifier] for identifier in node["screens"]]

    def test_records_what_depends_on_settings(self) -> None:
        flow = flow_of(self.SOURCE)
        prompt, alert = self.stage_screens(flow, "scan")
        self.assertEqual(prompt["options"], ["back", "List {label} contents"])
        self.assertEqual(
            prompt["option_conditions"],
            {"List {label} contents": [{"setting": "allow_listing", "default": False, "op": "truthy", "value": None}]},
        )
        self.assertEqual(alert["conditions"], [{"setting": "allow_listing", "default": False, "op": "falsy", "value": None}])
        self.assertEqual(
            [(variant["text"], variant["conditions"][0]["op"]) for variant in prompt["text"]["variants"]],
            [("Scan {label.lower()} item", "eq"), ("Scan item", "ne")],
        )
        # What the caller passes decides a check on an argument outright.
        self.assertEqual(self.stage_screens(flow, "confirm")[0]["options"], [])
        self.assertEqual(self.stage_screens(flow, "scan")[0]["options"][0], "back")

    def test_applying_settings_narrows_to_what_one_app_shows(self) -> None:
        flow = flow_of(self.SOURCE)
        defaults = apply_settings(flow, {})
        prompt, alert = self.stage_screens(defaults, "scan")
        self.assertEqual(prompt["options"], ["back"])
        self.assertEqual((prompt["text"]["text"], prompt["text"]["preview"]), ("Scan {label.lower()} item", "Scan po item"))
        self.assertIn("span", prompt["text"])
        self.assertEqual(alert["text"]["text"], "Listing is off")
        self.assertEqual(defaults["title"], "Receive PO")

        custom = apply_settings(flow, {"label": "RMA", "allow_listing": True, "mode": "QUICK"})
        (prompt,) = self.stage_screens(custom, "scan")
        self.assertEqual(prompt["options"], ["back", "List RMA contents"])
        self.assertEqual(prompt["text"]["text"], "Scan item")
        self.assertEqual(custom["title"], "Receive RMA")
        self.assertEqual(custom["settings_applied"], {"label": "RMA", "allow_listing": True, "mode": "QUICK"})
        self.assertEqual(apply_settings(flow, {"label": "  "})["title"], "Receive PO")
        # The unapplied flow is untouched.
        self.assertEqual(len(self.stage_screens(flow, "scan")), 2)


class TriggerTests(unittest.TestCase):
    def test_steps_record_the_button_or_option_that_causes_them(self) -> None:
        flow = flow_of("""
            BACK = "Back"

            async def _scan(client):
                code = await client.handset_input("Scan", options=["back", "List contents"])
                if code == "back":
                    return {"status": "cancel"}
                if code == "List contents":
                    return {"status": "option", "option": code}
                return {"status": "ok", "code": code}

            async def start(client, user, config):
                listing = "List contents"
                stage = "scan"
                while True:
                    if stage == "scan":
                        result = await _scan(client)
                        if result["status"] == "cancel":
                            return
                        if result["status"] == "option" and result.get("option") == listing:
                            stage = "list"
                        else:
                            stage = "confirm"
                    elif stage == "list":
                        answer = await client.handset_input("Pick", type="select", options=["A", "back"])
                        if str(answer).strip().lower() == "back":
                            stage = "scan"
                        else:
                            stage = "confirm"
                    elif stage == "confirm":
                        action = await client.handset_input("Sure?", type="buttons", options=["Confirm", BACK])
                        if action == BACK:
                            stage = "scan"
                        else:
                            stage = "done"
                    elif stage == "tidy":
                        reply = await client.handset_input("Next?", options=["back", "done"])
                        action = _clean(reply).lower()
                        if action == "done":
                            return
                        if action == "back":
                            stage = "confirm"
                    elif stage == "done":
                        outcome = await _scan(client)
                        if outcome.get("status") != "ok":
                            stage = "confirm"
                        stage = "scan"
        """)
        triggers = {(edge["from"], edge["to"]): edge["triggers"] for edge in flow["edges"] if edge["kind"] != "call"}
        self.assertEqual(triggers[("start/scan", "start/<exit>")], ["back"])
        self.assertEqual(triggers[("start/scan", "start/list")], ["List contents"])
        self.assertEqual(triggers[("start/list", "start/scan")], ["back"])
        self.assertEqual(triggers[("start/list", "start/confirm")], ["not:back"])
        self.assertEqual(triggers[("start/confirm", "start/scan")], ["Back"])
        self.assertEqual(triggers[("start/confirm", "start/done")], ["not:Back"])
        self.assertEqual(triggers[("start/done", "start/confirm")], ["back"])
        self.assertEqual(triggers[("start/done", "start/scan")], [])
        # A reply tidied into another variable still links to its button.
        self.assertEqual(triggers[("start/tidy", "start/<exit>")], ["done"])
        self.assertEqual(triggers[("start/tidy", "start/confirm")], ["back"])


class ShippedProcessTests(unittest.TestCase):
    def test_bin_to_bin_move_flow(self) -> None:
        flow = extract_flow(resolve_script("Move/bin_to_bin_move.py"))
        self.assertEqual(
            edges(flow, "transition"),
            {("start/input_from_location", "start/input_to_location"),
             ("start/input_to_location", "start/input_from_location"),
             ("start/input_to_location", "start/confirm_move"),
             ("start/confirm_move", "start/input_to_location"),
             ("start/confirm_move", "start/perform_move"),
             ("start/perform_move", "start/input_from_location"),
             ("start/perform_move", "start/input_to_location")},
        )
        self.assertIn("Scan FROM Location", to_mermaid(flow))

    def test_shared_flows_appear_as_external_nodes(self) -> None:
        flow = extract_flow(resolve_script("Receive/receive_asn.py"))
        external = {node["label"] for node in flow["nodes"] if node["kind"] == "external"}
        self.assertIn("scan_serials.run", external)

    def test_every_editable_text_span_points_at_its_string(self) -> None:
        checked = 0
        for flow in discover_flows():
            lines = (SOURCE_ROOT / flow["script_location"]).read_bytes().split(b"\n")
            for screen in flow["screens"]:
                text = screen["text"]
                if "span" not in text or "file" in text:
                    continue
                span = text["span"]
                segment = lines[span["line"] - 1:span["end_line"]]
                segment[-1] = segment[-1][:span["end_col"]]
                segment[0] = segment[0][span["col"]:]
                node = ast.parse("(" + b"\n".join(segment).decode() + ")", mode="eval").body
                if text["kind"] == "literal":
                    self.assertEqual(ast.literal_eval(node), text["text"], screen["id"])
                else:
                    self.assertIsInstance(node, ast.JoinedStr, screen["id"])
                checked += 1
        self.assertGreater(checked, 300)


class ReplaceTextTests(unittest.TestCase):
    SOURCE = textwrap.dedent("""
        DONE = "All done"

        async def start(client, user, config):
            code = await client.handset_input("Scan item", type="input")
            await client.alert(
                f"Moved {code!r} to {config['bin']:>5}\\n"
                f"Total: {total}"
            )
            await client.alert(error or "Unknown error")
            await client.alert(DONE, severity="info")
            return {"status": "ok"}
    """)

    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "process.py"
        self.path.write_text(self.SOURCE, encoding="utf-8")

    def texts(self) -> list:
        return [screen["text"] for screen in extract_flow(self.path)["screens"]]

    def edit(self, index: int, new_text: str, *, fallback: bool = False) -> dict:
        text = self.texts()[index]
        text = text["fallback"] if fallback else text
        return replace_text(self.path, text["span"], text["text"], new_text)

    def test_rewrites_a_literal_and_leaves_the_rest_alone(self) -> None:
        flow = self.edit(0, 'Scan the "item" label\nthen wait')
        self.assertEqual(flow["screens"][0]["text"]["text"], 'Scan the "item" label\nthen wait')
        source = self.path.read_text(encoding="utf-8")
        self.assertIn('"Scan the \\"item\\" label\\nthen wait"', source)
        self.assertEqual(source.replace('"Scan the \\"item\\" label\\nthen wait"', '"Scan item"'), self.SOURCE)

    def test_rewrites_a_template_keeping_values_and_formatting(self) -> None:
        self.assertEqual(self.texts()[1]["placeholders"], ["code!r", "config['bin']:>5", "total"])
        new_text = "{total} in total. {code!r} is now in {config['bin']:>5} {literally}"
        self.edit(1, new_text)
        self.assertEqual(self.texts()[1]["text"], new_text)
        self.assertEqual(self.texts()[1]["placeholders"], ["total", "code!r", "config['bin']:>5"])
        self.assertIn("{{literally}}", self.path.read_text(encoding="utf-8"))

    def test_refuses_to_drop_or_invent_runtime_values(self) -> None:
        with self.assertRaisesRegex(TextEditError, "Missing: {total}"):
            self.edit(1, "Moved {code!r} to {config['bin']:>5}")
        self.edit(1, "{code!r} {config['bin']:>5} {total} {__import__('os').getcwd()}")
        self.assertIn("{{__import__('os').getcwd()}}", self.path.read_text(encoding="utf-8"))
        self.assertEqual(len(self.texts()[1]["placeholders"]), 3)

    def test_edits_fallbacks_and_constants(self) -> None:
        self.edit(2, "Something went wrong", fallback=True)
        self.edit(3, "Finished")
        source = self.path.read_text(encoding="utf-8")
        self.assertIn('error or "Something went wrong"', source)
        self.assertIn('DONE = "Finished"', source)

    def test_refuses_stale_or_blank_edits_without_touching_the_file(self) -> None:
        text = self.texts()[0]
        with self.assertRaisesRegex(TextEditError, "changed since"):
            replace_text(self.path, text["span"], "Scan something else", "New")
        with self.assertRaisesRegex(TextEditError, "changed since"):
            replace_text(self.path, {**text["span"], "col": text["span"]["col"] + 1}, text["text"], "New")
        with self.assertRaisesRegex(TextEditError, "blank"):
            self.edit(0, "   ")
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.SOURCE)

    def test_every_shipped_text_survives_an_edit_round_trip(self) -> None:
        """Appending to every template or multi-line text of every process changes only that text."""
        checked = 0
        for flow in discover_flows():
            source = (SOURCE_ROOT / flow["script_location"]).read_bytes()
            for index, screen in enumerate(flow["screens"]):
                text = screen["text"]
                if "span" not in text or "file" in text or text.get("via") == "parameter":
                    continue
                # Plain one-line strings are covered above; these are the shapes that can go wrong.
                if text["kind"] == "literal" and text["span"]["line"] == text["span"]["end_line"]:
                    continue
                self.path.write_bytes(source)
                updated = replace_text(self.path, text["span"], text["text"], text["text"] + " (edited)")
                self.assertEqual(updated["screens"][index]["text"]["text"], text["text"] + " (edited)", screen["id"])
                self.assertEqual(
                    [other["text"].get("text") for position, other in enumerate(updated["screens"]) if position != index
                     and other["text"].get("span") != updated["screens"][index]["text"]["span"]],
                    [other["text"].get("text") for position, other in enumerate(flow["screens"]) if position != index
                     and other["text"].get("span") != text["span"]],
                    screen["id"],
                )
                checked += 1
        self.assertGreater(checked, 150)


if __name__ == "__main__":
    unittest.main()
