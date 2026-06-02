"""Shared constants for clinical trial monitor sources."""

# Browser automation constants
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)

STEALTH_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
Object.defineProperty(navigator, 'languages', {get: () => ['zh-CN', 'zh', 'en-US', 'en']});
Object.defineProperty(navigator, 'platform', {get: () => 'Win32'});
"""

# Study phase pattern (used in settings.py and csv_exporter.py)
PHASE_PATTERN_STRING = (
    r"(?:"
    r"[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+(?:/[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+)*(?:a|b)?期|"
    r"[IVX]+(?:/[IVX]+)*(?:a|b)?期|"
    r"\d+(?:/\d+)*(?:a|b)?期|"
    r"phase\s*\d+(?:/\d+)*(?:a|b)?"
    r")"
)