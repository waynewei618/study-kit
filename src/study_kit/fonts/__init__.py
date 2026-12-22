"""Packaged rare-Han font subset located via importlib.resources."""

from importlib import resources

RARE_HAN_FONT_FILENAME = "RareHan.ttf"
RARE_HAN_FONT_FAMILY = "StudyKit Rare Han"


def rare_han_font_bytes() -> bytes:
    """Return raw TTF bytes of the bundled rare-Han subset."""
    resource = resources.files(__package__).joinpath(RARE_HAN_FONT_FILENAME)
    return resource.read_bytes()
