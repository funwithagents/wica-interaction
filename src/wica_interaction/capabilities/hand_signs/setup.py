"""``hand_signs``'s setup (specs/setup.md, "The app's types").

What the hand-sign input needs of the machine: the ``vision`` extra, required, and the models it
loads, each item preparable and not required, since the first run downloads them:

- the hand detector's two, a palm detector and a hand landmark model, about 8 MB together
  (``OnnxHandDetector``);
- the HaGRID gesture classifier, about 45 MB (``HaGRIDResNetClassifier``).

They are files of vision-modules' cache (``default_model_path``), named and fetched as the library
does, with its ``ensure_model``. vision-modules, a dependency of the app, is imported only inside
the functions that need it.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from wica_interaction.setup import (
    describe,
    extra_item,
    field,
    item,
    no_item,
    parse_problems,
    probed,
)

# What the `vision` extra brings.
VISION_MODULES = ("cv2", "onnxruntime", "PIL.Image")


@dataclass(frozen=True)
class Model:
    """What one item stands for: its id and title, what is downloaded, whether it is on the
    machine, and how to fetch it."""

    id: str
    title: str
    what: str
    cached: Callable[[], bool]
    fetch: Callable[[], None]


def _detector_files() -> list[tuple[str, str, str]]:
    """The hand detector's model files: the name in the cache, the URL and the SHA-256 of each."""
    from vision_modules.hand import OnnxHandDetector as Detector

    return [
        (Detector.PALM_FILENAME, Detector.PALM_URL, Detector.PALM_SHA256),
        (Detector.LANDMARK_FILENAME, Detector.LANDMARK_URL, Detector.LANDMARK_SHA256),
    ]


def _classifier_files() -> list[tuple[str, str, str]]:
    """The gesture classifier's one, the same way."""
    from vision_modules.gesture_classifier import HaGRIDResNetClassifier as Classifier

    return [(Classifier.MODEL_FILENAME, Classifier.MODEL_URL, Classifier.MODEL_SHA256)]


def _cached(files: list[tuple[str, str, str]]) -> bool:
    from vision_modules.hand import default_model_path

    return all(default_model_path(name).is_file() for name, _, _ in files)


def _fetch(files: list[tuple[str, str, str]]) -> None:
    from vision_modules.hand import default_model_path, ensure_model

    for name, url, sha256 in files:
        ensure_model(default_model_path(name), url, sha256)


# The models, in the order they load. A test replaces this tuple to stub the lookups.
MODELS: tuple[Model, ...] = (
    Model(
        "model:hand-detector",
        "Hand detector models",
        "the palm detector and the hand landmark model (about 8 MB)",
        lambda: _cached(_detector_files()),
        lambda: _fetch(_detector_files()),
    ),
    Model(
        "model:gesture-classifier",
        "Gesture classifier model",
        "the HaGRID gesture classifier (about 45 MB)",
        lambda: _cached(_classifier_files()),
        lambda: _fetch(_classifier_files()),
    ),
)


def _load_all(max_hands: int) -> str:
    """Load the hand detector and the gesture classifier, then release them: the probe."""
    from vision_modules.gesture_classifier import HaGRIDResNetClassifier
    from vision_modules.hand import OnnxHandDetector

    detector = OnnxHandDetector(num_hands=max_hands)
    try:
        HaGRIDResNetClassifier().close()
    finally:
        detector.close()
    return "Loaded the hand detector and the gesture classifier, then released them."


def config_schema() -> dict[str, Any]:
    from wica_interaction.capabilities.hand_signs.config import HandSignsConfig

    defaults = {f.name: f.default for f in dataclasses.fields(HandSignsConfig)}
    return describe(
        "Hand signs",
        {
            "type": "object",
            "properties": {
                "threshold": field(
                    "number",
                    "How sure the classifier must be for a sign to count, 0 to 1.",
                    default=defaults["threshold"],
                    minimum=0,
                    maximum=1,
                ),
                "fps": field(
                    "number",
                    "How many camera frames a second are looked at.",
                    default=defaults["fps"],
                    exclusiveMinimum=0,
                ),
                "max_hands": field(
                    "integer",
                    "How many hands are followed at once.",
                    default=defaults["max_hands"],
                    minimum=1,
                ),
                "hold_s": field(
                    "number",
                    "How long a sign is held before it counts, in seconds.",
                    default=defaults["hold_s"],
                    minimum=0,
                ),
                "release_hold_s": field(
                    "number",
                    "How long a sign is gone before it counts as gone, in seconds.",
                    default=defaults["release_hold_s"],
                    minimum=0,
                ),
            },
        },
    )


def required_extras(config: dict[str, Any]) -> list[str]:
    return ["wica-interaction[vision]"]


def check_config(config: dict[str, Any]) -> list[dict[str, Any]]:
    """The capability's own parser on its block."""
    from wica_interaction.capabilities.hand_signs.config import HandSignsConfig

    return parse_problems(lambda: HandSignsConfig.from_dict(config, path="<config>"))


def _model_item(model: Model) -> dict[str, Any]:
    try:
        ready = model.cached()
    except Exception as exc:  # noqa: BLE001 - a cache it cannot read is unknown, not a raise
        return item(
            model.id,
            model.title,
            "unknown",
            f"Could not look it up ({exc}).",
            preparable=True,
            required=False,
        )
    if ready:
        return item(
            model.id,
            model.title,
            "ready",
            "Downloaded.",
            preparable=True,
            required=False,
        )
    return item(
        model.id,
        model.title,
        "missing",
        f"Not downloaded yet: {model.what}. The first session downloads it.",
        preparable=True,
        required=False,
    )


def check_setup(
    config: dict[str, Any], *, base_dir: str | None = None
) -> list[dict[str, Any]]:
    extra = extra_item("vision", VISION_MODULES)
    if extra["status"] != "ready":
        return [extra]
    return [extra, *(_model_item(model) for model in MODELS)]


def prepare(
    config: dict[str, Any],
    item: str,
    *,
    on_progress: Callable[[dict[str, Any]], None] | None = None,
    base_dir: str | None = None,
) -> None:
    model = next((m for m in MODELS if m.id == item), None)
    if model is None:
        raise no_item(item)
    if model.cached():
        return
    if on_progress is not None:
        on_progress(
            {"fraction": None, "message": f"Downloading the {model.title.lower()}"}
        )
    model.fetch()
    if on_progress is not None:
        on_progress({"fraction": 1.0, "message": "Downloaded"})


def options(
    name: str, config: dict[str, Any], *, base_dir: str | None = None
) -> list[dict[str, Any]]:
    return []


def probe(config: dict[str, Any], *, base_dir: str | None = None) -> dict[str, Any]:
    max_hands = config.get("max_hands", 2)
    return probed(lambda: _load_all(max_hands))
