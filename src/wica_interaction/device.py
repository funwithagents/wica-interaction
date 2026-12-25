"""``Device``, the hardware a capability reads or drives, behind a class of a declared kind
(specs/device.md).

A body fills named slots with its devices (``microphone``, ``camera``, ``speaker``, or a name of
its own), and a capability is given the device in each slot it needs: it never reads the body. A
kind is a class named ``…Device``; a client adds one by subclassing ``Device``, and nothing is
registered, since what provides it and what needs it import the same class.

The kinds the core ships each have a module of their own, with what the device carries and what
every body's device of that kind shares: ``microphone_device``, ``camera_device`` and
``speaker_device``. Each imports this module and none of the others.
"""

from __future__ import annotations


class Device:
    """One piece of hardware a capability reads or drives.

    ``open`` and ``close`` run on the app loop, when the device's body is entered and when it
    exits; both do nothing by default, and a device may leave its hardware to first use (a webcam
    is opened by its feed, when something reads it). An ``open`` that raises costs that device
    only: its slot is left empty, with one line in the body's ``missing``."""

    async def open(self) -> None:
        """Bring the device up (or nothing to do)."""

    async def close(self) -> None:
        """Release the device (or nothing to do)."""

    @property
    def error(self) -> str | None:
        """Why the device stopped working on its own; ``None`` while healthy."""
        return None
