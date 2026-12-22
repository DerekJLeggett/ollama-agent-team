"""Live room probe: does a paintball hit on another player produce a splat?

Connects two players to the minime room over the same websocket protocol the
drive page uses. A joins with an empty route and takes the room's street from
the hello snapshot, so the street is not replaced. A then arms its radar and
fires; the script prints the splats the room sends back and B's health.
"""

import asyncio
import json
import sys
import time

from websockets.asyncio.client import connect

URL = sys.argv[1] if len(sys.argv) > 1 else "ws://192.168.1.238:8782"


async def join(ws, name, route, mode="drive"):
    await ws.send(json.dumps({"kind": "join", "name": name, "mode": mode, "route": route}))
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        raw = await asyncio.wait_for(ws.recv(), timeout=5)
        msg = json.loads(raw)
        if msg.get("kind") == "hello":
            return msg["playerId"], msg.get("world", {})
    raise RuntimeError("no hello")


async def main():
    async with connect(URL, max_size=None) as a_ws, connect(URL, max_size=None) as b_ws:
        a_id, world = await join(a_ws, "ProbeA", [])
        route = world.get("route") or []
        print("A", a_id, "route points", len(route))
        b_id, _ = await join(b_ws, "ProbeB", route)
        print("B", b_id)

        async def pump(ws, box):
            try:
                while True:
                    msg = json.loads(await ws.recv())
                    if msg.get("kind") == "snapshot":
                        box["snapshot"] = msg
            except asyncio.CancelledError:
                pass
            except Exception as exc:  # noqa: BLE001 - report, do not hang
                box["error"] = repr(exc)

        box_a, box_b = {}, {}
        tasks = [asyncio.create_task(pump(a_ws, box_a)), asyncio.create_task(pump(b_ws, box_b))]
        try:
            for _ in range(40):
                if box_a.get("snapshot") and box_b.get("snapshot"):
                    break
                await asyncio.sleep(0.1)
            snap = box_a.get("snapshot") or {}
            rows = {p["id"]: p for p in snap.get("players", [])}
            print("players", [(p["id"], p["name"], round(p["lat"], 6), round(p["lon"], 6)) for p in snap.get("players", [])])
            print("splat before firing", snap.get("splats"))

            seq = 0
            hit = None
            started = time.monotonic()
            while time.monotonic() - started < 8.0 and hit is None:
                seq += 1
                await a_ws.send(json.dumps({"kind": "input", "seq": seq, "fire": True, "auto": True}))
                await asyncio.sleep(0.1)
                snap = box_a.get("snapshot") or {}
                splats = snap.get("splats") or []
                mine = [s for s in splats if s.get("shooter") == a_id and s.get("victim") == b_id]
                if mine:
                    hit = mine[-1]
            snap = box_a.get("snapshot") or {}
            rows = {p["id"]: p for p in snap.get("players", [])}
            print("hit after", round(time.monotonic() - started, 2), "s:", hit)
            print("A row", rows.get(a_id))
            print("B row", rows.get(b_id))
            if hit:
                a, b = rows[a_id], rows[b_id]
                print("splat altitude", hit.get("altitude"), "ageMs", hit.get("ageMs"))
                print("distance splat to B, m", round(haversine(hit["lat"], hit["lon"], b["lat"], b["lon"]), 2))
        finally:
            for task in tasks:
                task.cancel()
            await a_ws.send(json.dumps({"kind": "leave"}))
            await b_ws.send(json.dumps({"kind": "leave"}))
            await asyncio.sleep(0.2)


def haversine(lat1, lon1, lat2, lon2):
    import math

    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


if __name__ == "__main__":
    asyncio.run(main())
