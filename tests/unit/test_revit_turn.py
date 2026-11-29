# -*- coding: utf-8 -*-
"""Requests to one Revit port take turns; different ports do not wait."""
import asyncio

from tools.instance_router import revit_turn

# Ports no Revit uses, so a running connector never holds these turns.
PORT_A, PORT_B = 59001, 59002


async def _overlap(ports):
    """Run one holder per port at once; return how many held a turn together."""
    inside = 0
    most = 0

    async def hold(port):
        nonlocal inside, most
        async with revit_turn(port):
            inside += 1
            most = max(most, inside)
            await asyncio.sleep(0.05)
            inside -= 1

    await asyncio.gather(*(hold(port) for port in ports))
    return most


async def test_same_port_takes_turns():
    assert await _overlap([PORT_A] * 4) == 1


async def test_different_ports_do_not_wait():
    assert await _overlap([PORT_A, PORT_B]) == 2


async def test_turn_is_given_back_after_an_error():
    try:
        async with revit_turn(PORT_A):
            raise RuntimeError("request failed")
    except RuntimeError:
        pass
    assert await asyncio.wait_for(_overlap([PORT_A]), timeout=2) == 1
