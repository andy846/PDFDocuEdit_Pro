"""Resolution tiers shared by the AFP view and the headless worker."""
from math import ceil

PREVIEW_DPI = (96, 144, 192, 240, 300)


def preview_dpi(scale, pixel_ratio):
    required = ceil(PREVIEW_DPI[0] * scale * pixel_ratio)
    return next((dpi for dpi in PREVIEW_DPI if dpi >= required), PREVIEW_DPI[-1])
