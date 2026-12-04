import keyboard


class HotkeyManager:
    """Register and remove Consult Eater global hotkeys."""

    def __init__(self):
        self.registered_hotkeys = []

    def register(self, shortcut, callback):
        hotkey_id = keyboard.add_hotkey(
            shortcut,
            callback,
            suppress=False,
            trigger_on_release=False,
        )

        self.registered_hotkeys.append(hotkey_id)

    def cleanup(self):
        for hotkey_id in self.registered_hotkeys:
            keyboard.remove_hotkey(hotkey_id)

        self.registered_hotkeys.clear()