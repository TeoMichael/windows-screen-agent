import base64
import time
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image

DEFAULT_SCREENSHOT_MAX_WIDTH = 1280


@dataclass(frozen=True)
class ScreenSnapshot:
    """A screenshot as the planner sees it.

    width/height are the size of the image sent to the model; planners return
    coordinates in that space. screen_width/screen_height are the real screen
    size, used to map those coordinates back before acting (0 = same as image).
    """

    path: Path
    width: int
    height: int
    data_url: str
    screen_width: int = 0
    screen_height: int = 0


def capture_screen(
    screens_dir: Path,
    backend: Any,
    max_width: int = DEFAULT_SCREENSHOT_MAX_WIDTH,
) -> ScreenSnapshot:
    screens_dir.mkdir(parents=True, exist_ok=True)
    image = backend.screenshot()
    screen_width, screen_height = image.width, image.height
    if max_width and image.width > max_width:
        new_height = max(1, round(image.height * max_width / image.width))
        image = image.resize((max_width, new_height), Image.Resampling.LANCZOS)

    path = screens_dir / f"screen-{int(time.time() * 1000)}.png"
    image.save(path, format="PNG")

    buffer = BytesIO()
    image.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")

    return ScreenSnapshot(
        path=path,
        width=image.width,
        height=image.height,
        data_url=f"data:image/png;base64,{encoded}",
        screen_width=screen_width,
        screen_height=screen_height,
    )


def to_screen_point(snapshot: ScreenSnapshot, x: int, y: int) -> tuple[int, int]:
    """Map a point on the planner's image to a pixel on the real screen."""
    screen_width = snapshot.screen_width or snapshot.width
    screen_height = snapshot.screen_height or snapshot.height
    return (
        _scale(x, snapshot.width, screen_width),
        _scale(y, snapshot.height, screen_height),
    )


def normalized_to_image_point(x: int, y: int, *, width: int, height: int) -> tuple[int, int]:
    """Map a point on a 0-1000 grid (Qwen3-VL, UI-TARS) to image pixels."""
    return _scale(x, 1000, width), _scale(y, 1000, height)


def _scale(value: int, source_size: int, target_size: int) -> int:
    scaled = round(int(value) * target_size / source_size)
    return max(0, min(target_size - 1, scaled))
