import json
import tempfile
import unittest
from pathlib import Path

import state
from energy import summarize
from pairing import Item
from tests.fixtures import BATTERY_NAME, METER_NAME, snapshot

NOW = 1_796_140_000.0


def build(**changes):
    values = dict(now=NOW, poll_s=10, snapshot=snapshot(), summary=summarize(snapshot(), 2.7), today=None,
                  note="", names={"B2C3": "Garage"}, quarters=[], pairing_active=False, pairing_remaining_s=0,
                  pairing_items=[], warnings=(), pi={}, hour=None)
    values.update(changes)
    return state.build(**values)


class StateTest(unittest.TestCase):
    def test_each_device_is_listed_with_its_own_name(self):
        # When the state is built
        devices = {device["name"]: device for device in build()["devices"]}

        # Then the battery carries its own name
        self.assertEqual(devices[BATTERY_NAME]["own"], "Garage")

    def test_an_offline_device_is_marked_with_the_time_it_went_away(self):
        # Given the battery stopped answering
        offline = snapshot(offline={BATTERY_NAME}, offline_since={BATTERY_NAME: NOW - 60})

        # When the state is built
        devices = {device["name"]: device for device in build(snapshot=offline)["devices"]}

        # Then it is offline since a minute ago
        self.assertEqual((devices[BATTERY_NAME]["online"], devices[BATTERY_NAME]["offline_since"]), (False, NOW - 60))

    def test_the_pairing_checklist_is_included(self):
        # Given a device waiting for its button
        items = [Item(METER_NAME, True), Item("battery-ABCDEF", False)]

        # When the state is built during pairing
        pairing = build(pairing_active=True, pairing_remaining_s=300, pairing_items=items)["pairing"]

        # Then the web can show the same checklist
        self.assertEqual([item["paired"] for item in pairing["items"]], [True, False])

    def test_no_token_or_id_ends_up_in_the_state(self):
        # Given a meter reading with an id
        reading = snapshot(meter={"power_w": 1, "unique_id": "secret-id"})

        # When the state is built
        text = json.dumps(build(snapshot=reading, summary=summarize(reading, 2.7)))

        # Then the id is not in it
        self.assertNotIn("secret-id", text)

    def test_the_file_is_replaced_in_one_step(self):
        # Given a state file
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"

            # When a state is written
            state.StateFile(path).write({"v": 1})

            # Then it reads back and no temporary file is left
            self.assertEqual((json.loads(path.read_text()), sorted(p.name for p in Path(directory).iterdir())),
                             ({"v": 1}, ["state.json"]))


if __name__ == "__main__":
    unittest.main()
