"""遥控器的内置键码和可配置的普通按键。"""

CODES = {"back": 158, "home": 172, "ok": 353, "left": 105, "right": 106, "up": 103, "down": 108}


ALL_KEYS = set(CODES) | {"mute", "input", "power", "youtube", "netflix", "volup", "voldown"}
