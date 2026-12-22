"""Verify the public endpoint with an isolated test account. Leaves the order unplaced."""

import argparse
import asyncio

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def smoke(base):
    async with httpx.AsyncClient(timeout=40, trust_env=False) as c:
        health = (await c.get(base + "/health")).raise_for_status().json()
        assert health["dishes"] == 3000 and health["restaurants"] == 120
        profile = {
            "diet": "veg",
            "allergens": ["peanut"],
            "city": "Bengaluru",
            "budget": 500,
        }
        token = (
            (await c.post(base + "/api/eval/token", json=profile))
            .raise_for_status()
            .json()["token"]
        )
        c.headers["Authorization"] = "Bearer " + token
        async with streamable_http_client(base + "/mcp", http_client=c) as (r, w, _):
            async with ClientSession(r, w) as session:
                await session.initialize()
                names = {t.name for t in (await session.list_tools()).tools}
                assert names == set(
                    "search_restaurants get_menu add_to_cart view_cart preview_order place_order track_order cancel_order".split()
                )
                result = await session.call_tool(
                    "search_restaurants",
                    {"min_spice": 4, "max_eta": 30, "max_price": 299},
                )
                assert not result.isError
                dish = result.structuredContent["restaurants"][0]["matches"][0]
                assert dish["veg_type"] == "veg" and "peanut" not in dish["allergens"]
                assert dish["price"] < 300 and dish["eta_minutes"] <= 30
                await session.call_tool("add_to_cart", {"dish_id": dish["id"]})
                preview = (
                    await session.call_tool("preview_order", {})
                ).structuredContent
                assert preview["confirmation_id"] and preview["total"] == dish["price"]
                print(
                    "8 MCP tools available. Preview only:",
                    dish["name"],
                    preview["total"],
                    "INR,",
                    dish["eta_minutes"],
                    "min.",
                )
        assert not (await c.get(base + "/api/orders")).raise_for_status().json()
        print("PASS. No order placed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("base", nargs="?", default="http://127.0.0.1:8000")
    asyncio.run(smoke(parser.parse_args().base.rstrip("/")))
