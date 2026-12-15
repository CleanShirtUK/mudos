import unittest

from mudosd.providers.emulation import _eden_controls_ini, _face_buttons


class Buttons(unittest.TestCase):
    def test_two_pads(self):
        xbox = {"guid": "0" * 32, "labels": [1, 2, 3, 4],
                "buttons": {str(i): {"type": "button", "index": i + 5} for i in range(4)}}
        switch = dict(xbox, labels=[2, 1, 4, 3])
        self.assertEqual(_face_buttons(switch), _face_buttons(xbox, False))
        self.assertEqual(_face_buttons({}), _face_buttons(xbox))
        names = _eden_controls_ini([switch, xbox])
        positions = _eden_controls_ini([switch, xbox], names=False)
        for key in "abxy":
            suffix = "_button_" + key
            self.assertEqual(names["player_0" + suffix], positions["player_0" + suffix])
            self.assertNotEqual(names["player_1" + suffix], positions["player_1" + suffix])
