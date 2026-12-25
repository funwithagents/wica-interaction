"""Functional tests for the base of every device (specs/device.md, "Devices")."""

from __future__ import annotations

import asyncio

from wica_interaction.device import Device


def test_a_device_opens_and_closes_to_nothing_and_is_healthy_by_default() -> None:
    """A kind is a class to subclass: what a device does not say, it does not have."""
    device = Device()
    asyncio.run(device.open())
    asyncio.run(device.close())
    assert device.error is None
