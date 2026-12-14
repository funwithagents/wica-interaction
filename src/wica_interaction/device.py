"""What a body's camera gives whoever reads it (specs/gesture-input.md, "Frames come from the
embodiment"): the feed's shape, and its adapter over a frame source.

In the core because two areas meet on it: each body hands a feed over, and the hand-sign input
samples it (specs/project.md, "Layout").
"""

from __future__ import annotations

from typing import Protocol

from vision_modules import FrameLike, FrameSource, StreamProvider


class CameraFeed(Protocol):
    """A latest-value frame slot the hand stage samples, with its lifecycle and its health.

    What the hand-sign input requires of the camera a body hands it (specs/gesture-input.md,
    "Frames come from the embodiment"): the shape the library's stages sample — ``latest()``
    returning items carrying ``frame_id``, ``ts`` and a BGR ``image`` (``Upstream[FrameLike]``) —
    plus ``published_count`` (the achieved-rate counter), ``capture_error`` (the feed's own failure,
    when it has one to report) and ``open``/``close``, the module's only calls into the feed's
    lifecycle: ``start()`` opens it before the stages start, ``stop()`` closes it after they are
    joined. A feed the embodiment owns end to end (the robot's, alive for the whole session) makes
    both no-ops; a feed built for this module (a webcam's provider) starts and stops its capture
    thread there. The vocabulary is deliberately ``open``/``close``, not ``start``/``stop``: the
    bridge's own ``bridge.camera`` must never be stopped by this module (it would blind the bridge's
    face detection), and not matching its surface keeps an adapter in between.
    """

    def open(self) -> None:
        """Begin publishing (or nothing to do)."""
        ...

    def close(self) -> None:
        """Stop publishing (or nothing to do)."""
        ...

    def latest(self) -> FrameLike | None:
        """The newest frame, or ``None`` before the first (and, for a feed that resets, after)."""
        ...

    @property
    def published_count(self) -> int:
        """Frames published, ever — increments exactly once per published frame."""
        ...

    @property
    def capture_error(self) -> str | None:
        """The feed's own failure; ``None`` while healthy, or when it has none to report."""
        ...


class CameraSource(FrameSource, Protocol):
    """A ``FrameSource`` that paces itself to the configured fps and reports its own health — what
    ``StreamFeed`` wraps for a camera that is a source rather than a slot (the webcam).

    The library's ``FrameSource`` protocol — ``open``/``read``/``close``/``fps`` — plus
    ``capture_error``, so the Vision line can say *why* frames stopped. Every implementation obeys
    the same three rules: it paces itself to ``fps``; a missing frame is not the end of the stream
    (only ``close()`` makes ``read()`` return ``None`` — the provider would otherwise end its loop
    for good); and a failing read is recorded in ``capture_error`` and retried, never fatal.
    """

    @property
    def capture_error(self) -> str | None:
        """Why the last read failed; ``None`` while healthy (or before the first read)."""
        ...


class StreamFeed:
    """A ``CameraSource`` as a ``CameraFeed``: the library's ``StreamProvider`` (no mirror — the
    classifier sees the frame as captured) reading the source on its capture thread and publishing
    the newest ``Frame``. ``open()``/``close()`` start and stop the provider, which opens and closes
    the source; ``latest()`` and ``published_count`` are the provider's; ``capture_error`` the
    source's. The computer embodiment hands its webcam over through this (specs/gesture-input.md,
    "``StreamFeed``"); the robot needs none — the bridge already publishes a slot.
    """

    def __init__(self, source: CameraSource) -> None:
        self._source = source
        self._provider = StreamProvider(source, mirror=False)

    def open(self) -> None:
        self._provider.start()

    def close(self) -> None:
        self._provider.stop()

    def latest(self) -> FrameLike | None:
        return self._provider.latest()

    @property
    def published_count(self) -> int:
        return self._provider.published_count

    @property
    def capture_error(self) -> str | None:
        return self._source.capture_error
