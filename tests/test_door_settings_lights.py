"""The lights settings: device paths, and names and icons for every entity."""

from __future__ import annotations

import json
import unittest

from _stubs import INTEGRATION_DIR
from test_door_settings import _Base

EXPECTED = {'backlight_day': 20, 'backlight_night': 1, 'signal_led_day': 50, 'signal_led_night': 3}
CONFIG = (
    b'<DeviceDatabase Version="35">'
    b"<Backlight><BkDayBrightness>20</BkDayBrightness><BkNightBrightness>1</BkNightBrightness><SigDayBrightness>50</SigDayBrightness><SigNightBrightness>3</SigNightBrightness></Backlight>"
    b"</DeviceDatabase>"
)


class DefinitionTests(_Base):
    def test_values_are_read_from_the_device_paths(self) -> None:
        settings = [s for s in self.module.DOOR_SETTINGS if s.key in EXPECTED]
        self.assertEqual(self.module.parse_door_settings(CONFIG, settings)[1], EXPECTED)

    def test_every_entity_has_a_name_and_an_icon(self) -> None:
        for name in ("strings", "translations/en", "translations/de", "translations/cs", "icons"):
            data = json.loads((INTEGRATION_DIR / f"{name}.json").read_text("utf-8"))
            for setting in self.module.DOOR_SETTINGS:
                self.assertIn(setting.key, data["entity"][setting.platform], name)


if __name__ == "__main__":
    unittest.main()
