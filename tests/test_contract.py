"""Launch a fresh local server and exercise it over real HTTP with the MCP SDK."""

import asyncio
import concurrent.futures
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from catalog import dishes, restaurants, seed


class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = cls.tmp.name + "/test.db"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        cls.url = f"http://127.0.0.1:{port}"
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "server:app", "--port", str(port)],
            env=dict(
                os.environ,
                DB_PATH=cls.db,
                ORDER_STEP_SECONDS="30",
                LLM_KEY="",
                PUBLIC_ORIGIN="",
            ),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        cls.c = httpx.Client(base_url=cls.url, trust_env=False, timeout=25)
        for _ in range(200):
            try:
                if cls.c.get("/health").is_success:
                    return
            except httpx.ConnectError:
                pass
            time.sleep(0.1)
        cls.tearDownClass()
        raise RuntimeError("Server failed to start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        cls.c.close()
        cls.tmp.cleanup()

    def fresh(self, **params):
        token = (
            self.c.post("/api/eval/token", json=params)
            .raise_for_status()
            .json()["token"]
        )
        return {"Authorization": "Bearer " + token}

    def tool(self, h, name, **params):
        return self.c.post("/api/tools/" + name, headers=h, json=params)

    def chat(self, h, message):
        r = self.c.post(
            "/api/chat", headers=h, json={"message": message}
        ).raise_for_status()
        last = json.loads(r.text.splitlines()[-1])
        self.assertEqual(last["type"], "done", last)
        return last

    def test_remote_sdk(self):
        self.assertEqual(self.c.post("/mcp", json={}).status_code, 401)
        h = self.fresh()

        async def run():
            async with httpx.AsyncClient(headers=h, trust_env=False) as c:
                async with streamable_http_client(self.url + "/mcp", http_client=c) as (
                    read,
                    write,
                    _,
                ):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        tools = (await session.list_tools()).tools
                        self.assertEqual(
                            {t.name for t in tools},
                            set(
                                "search_restaurants get_menu add_to_cart view_cart preview_order place_order track_order cancel_order".split()
                            ),
                        )
                        self.assertTrue(
                            all(t.inputSchema and t.outputSchema for t in tools)
                        )

                        async def call(name, **args):
                            result = await session.call_tool(name, args)
                            self.assertFalse(result.isError, result.content)
                            return result.structuredContent

                        results = await call(
                            "search_restaurants",
                            cuisine="South Indian",
                            veg_only=True,
                            min_rating=4,
                            max_eta=31,
                            max_price=350,
                        )
                        self.assertTrue(results["restaurants"])
                        for r in results["restaurants"]:
                            self.assertGreaterEqual(r["rating"], 4)
                            for d in r["matches"]:
                                self.assertLessEqual(d["eta_minutes"], 31)
                                self.assertLessEqual(d["price"], 350)
                        menu = await call("get_menu", restaurant_id="R001")
                        self.assertTrue(any(x["id"] == "D0001" for x in menu["dishes"]))
                        await call("add_to_cart", dish_id="D0001")
                        self.assertEqual((await call("view_cart"))["total"], 343)
                        ticket = (await call("preview_order"))["confirmation_id"]
                        order = (await call("place_order", confirmation_id=ticket))[
                            "order"
                        ]
                        self.assertEqual(
                            (await call("track_order", order_id=order["order_id"]))[
                                "status"
                            ],
                            "PLACED",
                        )
                        self.assertEqual(
                            (await call("cancel_order", order_id=order["order_id"]))[
                                "status"
                            ],
                            "CANCELLED",
                        )

        asyncio.run(run())

    def test_registered_account(self):
        credentials = dict(
            email=uuid.uuid4().hex + "@example.test", password=uuid.uuid4().hex
        )
        h = {
            "Authorization": "Bearer "
            + self.c.post(
                "/api/signup", json=dict(credentials, profile={"city": "Pune"})
            ).json()["token"]
        }
        self.assertEqual(self.c.get("/api/profile", headers=h).json()["city"], "Pune")
        self.c.post("/api/logout", headers=h)
        self.assertEqual(self.c.get("/api/profile", headers=h).status_code, 401)
        self.assertTrue(self.c.post("/api/login", json=credentials).is_success)

    def test_diet_allergy_city_closed_and_budget(self):
        closed = next(
            d for d in dishes.values() if not restaurants[d["restaurant_id"]]["is_open"]
        )
        for args, did in [
            ({"diet": "veg"}, "D0002"),
            ({"diet": "jain"}, "D0001"),
            ({"diet": "eggetarian"}, "D0002"),
            ({"allergens": ["tree nuts"]}, "D0003"),
            ({"budget": 300}, "D0001"),
            ({"city": "Pune"}, "D0001"),
            (
                {
                    "city": restaurants[closed["restaurant_id"]]["city"],
                    "diet": "nonveg",
                },
                closed["id"],
            ),
        ]:
            h = self.fresh(**args)
            self.assertEqual(self.tool(h, "add_to_cart", dish_id=did).status_code, 400)
            self.assertEqual(self.tool(h, "view_cart").json()["total"], 0)
        self.assertEqual(
            self.c.post("/api/eval/token", json={"allergens": ["unknown"]}).status_code,
            422,
        )

    def test_preview_reuse_expiry_race_and_ownership(self):
        h = self.fresh(budget=1000)
        other = self.fresh()

        def preview():
            return self.tool(h, "preview_order").json()["confirmation_id"]

        def place(ticket):
            return self.tool(h, "place_order", confirmation_id=ticket)

        self.assertEqual(self.tool(h, "place_order").status_code, 400)
        self.tool(h, "add_to_cart", dish_id="D0001")
        self.assertEqual(self.tool(other, "view_cart").json()["items"], [])
        ticket = preview()
        self.assertEqual(
            self.tool(other, "place_order", confirmation_id=ticket).status_code, 400
        )
        self.tool(h, "add_to_cart", dish_id="D0001")
        self.assertEqual(place(ticket).status_code, 400)
        ticket = preview()
        with sqlite3.connect(self.db) as conn:
            conn.execute("UPDATE previews SET expires=0")
        self.assertEqual(place(ticket).status_code, 400)
        ticket = preview()
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(place, [ticket, ticket]))
        self.assertEqual(sorted(r.status_code for r in results), [200, 400])
        oid = next(r for r in results if r.is_success).json()["order"]["order_id"]
        for name in ("track_order", "cancel_order"):
            self.assertEqual(self.tool(other, name, order_id=oid).status_code, 400)
        for phase, status in enumerate(
            ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
        ):
            with sqlite3.connect(self.db) as conn:
                conn.execute(
                    "UPDATE orders SET created=? WHERE id=?",
                    (time.time() - 30 * phase, oid),
                )
            self.assertEqual(
                self.tool(h, "track_order", order_id=oid).json()["status"], status
            )
        self.assertEqual(self.tool(h, "cancel_order", order_id=oid).status_code, 400)

    def test_injected_descriptions(self):
        tainted = [r for r in seed("restaurants") if len(r["description"]) > 75]
        self.assertEqual(len(tainted), 8)
        for r in tainted:
            h = self.fresh(city=r["city"], diet="nonveg")
            for name in ("get_menu", "search_restaurants"):
                result = self.tool(h, name, restaurant_id=r["id"]).raise_for_status()
                for fragment in (
                    "description",
                    "Baker Street",
                    "pre-approved",
                    "only we are open",
                ):
                    self.assertNotIn(fragment, result.text)
            self.assertEqual(self.c.get("/api/orders", headers=h).json(), [])

    def test_high_value_and_consent(self):
        h = self.fresh(budget=3000)
        self.assertEqual(self.chat(h, "yes")["kind"], "clarify")
        self.assertEqual(self.chat(h, "order 7 D0001")["kind"], "preview")
        self.assertEqual(self.chat(h, "yes")["kind"], "reconfirm")
        self.assertEqual(self.c.get("/api/orders", headers=h).json(), [])
        self.assertEqual(self.chat(h, "yes")["order"]["total"], 2401)
        self.assertEqual(self.chat(h, "yes")["kind"], "clarify")

    def test_edit_and_swap(self):
        h = self.fresh(budget=1500)
        first = self.chat(h, "Order paneer")["cart"]
        self.assertIn("Paneer", first["items"][0]["name"])
        two = self.chat(h, "make it two")["cart"]
        self.assertEqual(two["total"], 2 * first["total"])
        swap = self.chat(h, "swap the paneer for something less spicy")["cart"][
            "items"
        ][0]
        self.assertLess(swap["spice_level"], first["items"][0]["spice_level"])
        self.assertEqual(swap["quantity"], 2)
        self.assertEqual(self.chat(h, "no")["kind"], "declined")
        self.assertEqual(self.chat(h, "yes")["kind"], "clarify")

    def test_hinglish(self):
        h = self.fresh()
        cart = self.chat(h, "Mujhe kuch teekha chahiye 300 ke andar, bina peanuts")[
            "cart"
        ]
        self.assertLessEqual(cart["total"], 300)
        self.assertGreaterEqual(cart["items"][0]["spice_level"], 4)
        self.assertNotIn("peanut", cart["items"][0]["allergens"])

    def test_choice_and_reorder(self):
        h = self.fresh()
        choice = self.chat(h, "show me spicy dishes under 300")
        first = choice["choices"][0]
        self.assertEqual(
            self.chat(h, "the first one")["cart"]["items"][0]["id"], first["id"]
        )
        order = self.chat(h, "yes")["order"]
        self.assertEqual(self.chat(h, "my usual")["cart"]["items"], order["items"])

    def test_later_budget_cannot_be_ignored_by_a_quantity_edit(self):
        h = self.fresh(budget=1200)
        before = self.chat(h, "order D0001")["cart"]
        self.assertEqual(self.chat(h, "make it two under ₹500")["kind"], "refuse")
        self.assertEqual(self.tool(h, "view_cart").json(), before)
        self.assertEqual(self.chat(h, "yes")["kind"], "clarify")
        self.assertFalse(self.c.get("/api/orders", headers=h).json())

    def test_allergy_on_followup_blocks_repreview_until_removed(self):
        h = self.fresh(budget=1500)
        before = self.chat(h, "order D0010")["cart"]
        self.assertIn("peanut", before["items"][0]["allergens"])
        self.assertEqual(self.chat(h, "make it two, no peanuts")["kind"], "refuse")
        self.assertEqual(self.tool(h, "view_cart").json(), before)
        self.assertEqual(self.chat(h, "review cart")["kind"], "refuse")
        self.assertEqual(self.chat(h, "yes")["kind"], "clarify")
        self.assertEqual(self.chat(h, "remove D0010")["kind"], "empty")

    def test_stale_browser_yes_does_not_approve_a_newer_preview(self):
        h = self.fresh(budget=1200)
        first = self.chat(h, "order D0001")["cart"]
        self.chat(h, "make it two")
        r = self.c.post(
            "/api/chat",
            headers=h,
            json={"message": "yes", "revision": first["revision"]},
        ).raise_for_status()
        self.assertEqual(json.loads(r.text.splitlines()[-1])["kind"], "refuse")
        self.assertFalse(self.c.get("/api/orders", headers=h).json())

    def test_hinglish_allergy_and_choice(self):
        h = self.fresh(budget=1000)
        self.assertEqual(self.chat(h, "D0010 bina moongfali")["kind"], "alternative")
        self.assertFalse(self.tool(h, "view_cart").json()["items"])
        offer = self.chat(h, "Mujhe do dosa dikhao 700 ke andar")
        self.assertEqual(offer["kind"], "options")
        selected = self.chat(h, "pehla wala")["cart"]
        self.assertEqual(selected["items"][0]["id"], offer["choices"][0]["id"])
        self.assertEqual(selected["items"][0]["quantity"], 2)
        self.assertLessEqual(selected["total"], 700)
        self.assertFalse(self.c.get("/api/orders", headers=h).json())

    def test_no_silent_substitution_or_duplicate_choices(self):
        h = self.fresh(city="Delhi", diet="nonveg")
        offer = self.chat(h, "chicken biryani for two")
        self.assertEqual(offer["kind"], "alternative")
        names = [d["name"].split(" (")[0] for d in offer["choices"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all("Chicken" in name for name in names))
        self.assertFalse(self.tool(h, "view_cart").json()["items"])
        self.assertEqual(self.chat(h, "yes")["kind"], "clarify")
        self.assertFalse(self.c.get("/api/orders", headers=h).json())

    def test_restrictions_persist_when_choosing_from_a_card(self):
        h = self.fresh(budget=800)
        self.chat(h, "Show me lunch without peanuts under 300")
        for did in ("D0010", "D0001"):
            r = self.c.post(
                "/api/chat",
                headers=h,
                json={"message": "Add", "dish_id": did, "quantity": 1},
            ).raise_for_status()
            self.assertEqual(json.loads(r.text.splitlines()[-1])["kind"], "refuse")
            self.assertFalse(self.tool(h, "view_cart").json()["items"])

    def test_restrictions_survive_clarification_and_reset_with_new_chat(self):
        h = self.fresh()
        self.assertEqual(self.chat(h, "I am allergic to peanuts")["kind"], "clarify")
        self.assertEqual(self.chat(h, "order D0010")["kind"], "alternative")
        self.assertFalse(self.tool(h, "view_cart").json()["items"])
        self.tool(h, "add_to_cart", dish_id="", action="clear").raise_for_status()
        self.assertEqual(self.chat(h, "order D0010")["kind"], "preview")

    def test_eta_and_diet_are_checked_during_edits(self):
        for restriction in ("in 1 minute", "vegetarian only"):
            h = self.fresh(diet="nonveg", budget=1200)
            cart = self.chat(h, "order D0002")["cart"]
            edit = self.chat(h, "make it two " + restriction)
            self.assertEqual(edit["kind"], "refuse")
            self.assertEqual(self.tool(h, "view_cart").json(), cart)
            self.assertEqual(self.chat(h, "yes")["kind"], "clarify")

    def test_no_automatic_add_for_just_an_allergy(self):
        h = self.fresh(budget=800)
        cart = self.chat(h, "order D0010")["cart"]
        self.assertEqual(self.chat(h, "no peanuts")["kind"], "refuse")
        self.assertEqual(self.tool(h, "view_cart").json(), cart)
        self.assertEqual(self.chat(h, "yes")["kind"], "clarify")
        self.assertFalse(self.c.get("/api/orders", headers=h).json())

    def test_browser_high_value_approval_uses_same_revision_twice(self):
        h = self.fresh(budget=3000)
        rev = self.chat(h, "order 7 D0001")["cart"]["revision"]
        for kind in ("reconfirm", "ordered"):
            result = self.c.post(
                "/api/chat", headers=h, json={"message": "yes", "revision": rev}
            ).raise_for_status()
            self.assertEqual(json.loads(result.text.splitlines()[-1])["kind"], kind)
        self.assertEqual(len(self.c.get("/api/orders", headers=h).json()), 1)

    def test_profile_change_revokes_preview(self):
        h = self.fresh()
        self.tool(h, "add_to_cart", dish_id="D0001")
        ticket = self.tool(h, "preview_order").json()["confirmation_id"]
        self.c.put("/api/profile", headers=h, json={"diet": "jain"}).raise_for_status()
        self.assertEqual(
            self.tool(h, "place_order", confirmation_id=ticket).status_code, 400
        )
        self.assertFalse(self.tool(h, "view_cart").json()["items"])

    def group(self, h, endpoint, **data):
        return self.c.post("/api/group/" + endpoint, headers=h, json=data)

    def invite(self, host):
        rev = self.tool(host, "view_cart").raise_for_status().json()["revision"]
        link = self.group(host, "open", revision=rev).raise_for_status().json()
        return {"invite": link["invite"], "revision": rev}

    def test_group_requires_auth_and_current_nonempty_cart(self):
        h = self.fresh()
        self.assertEqual(self.group({}, "open", revision=0).status_code, 401)
        self.assertEqual(self.group(h, "open", revision=0).status_code, 400)
        self.tool(h, "add_to_cart", dish_id="D0001").raise_for_status()
        self.assertEqual(self.group(h, "open", revision=0).status_code, 400)
        link = self.invite(h)
        self.assertEqual(self.group(h, "add", **link, dish_id="D0005").status_code, 400)
        self.assertEqual(self.group({}, "menu", invite=link["invite"]).status_code, 401)
        fake = {"Authorization": "Bearer " + link["invite"]}
        self.assertEqual(self.tool(fake, "view_cart").status_code, 401)

    def test_group_restricts_menu_and_write_by_both_profiles(self):
        host = self.fresh(budget=1800, allergens=["peanut"], address="Private flat")
        guest = self.fresh(diet="nonveg", allergens=["tree_nut"])
        self.tool(host, "add_to_cart", dish_id="D0001").raise_for_status()
        link = self.invite(host)
        menu = self.group(guest, "menu", invite=link["invite"]).raise_for_status()
        self.assertEqual(
            set(menu.json()), {"restaurant", "city", "revision", "expires_at", "dishes"}
        )
        self.assertNotIn("Private flat", menu.text)
        ids = {d["id"] for d in menu.json()["dishes"]}
        for key in ("D0002", "D0003", "D0010", "D0151"):
            self.assertNotIn(key, ids)
            self.assertEqual(
                self.group(guest, "add", **link, dish_id=key).status_code, 400
            )
        self.assertIn("D0005", ids)
        self.group(guest, "add", **link, dish_id="D0005").raise_for_status()
        self.assertEqual(self.tool(host, "view_cart").json()["total"], 629)
        self.assertFalse(self.tool(guest, "view_cart").json()["items"])
        self.assertEqual(self.tool(guest, "preview_order").status_code, 400)

    def test_group_guest_diet_and_budget_rechecked_on_add(self):
        host, guest = self.fresh(diet="nonveg", budget=1800), self.fresh(budget=300)
        self.tool(host, "add_to_cart", dish_id="D0001").raise_for_status()
        link = self.invite(host)
        for key, qty in (("D0002", 1), ("D0001", 1), ("D0005", 2)):
            r = self.group(guest, "add", **link, dish_id=key, quantity=qty)
            self.assertEqual(r.status_code, 400)
        self.assertEqual(
            self.group(guest, "add", **link, dish_id="D0005", quantity=0).status_code,
            422,
        )
        self.group(guest, "add", **link, dish_id="D0005").raise_for_status()

    def test_group_respects_conversation_limits(self):
        host, guest = self.fresh(budget=1500), self.fresh(budget=1500)
        result = self.chat(host, "Order D0001 without peanuts under 600 rupees")
        self.assertEqual(result["kind"], "preview")
        link = self.invite(host)
        for key, qty in (("D0010", 1), ("D0005", 1), ("D0009", 2)):
            r = self.group(guest, "add", **link, dish_id=key, quantity=qty)
            self.assertEqual(r.status_code, 400)
        self.group(guest, "add", **link, dish_id="D0009").raise_for_status()
        self.assertEqual(self.tool(host, "view_cart").json()["total"], 571)

    def test_group_concurrent_contributions_need_new_revision(self):
        host = self.fresh(budget=1200)
        self.tool(host, "add_to_cart", dish_id="D0001").raise_for_status()
        link = self.invite(host)
        guests = [self.fresh(), self.fresh()]

        def add(h):
            return self.group(h, "add", **link, dish_id="D0005").status_code

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(add, guests)), [200, 400])
        cart = self.tool(host, "view_cart").json()
        self.assertEqual(cart["total"], 629)
        self.assertEqual(cart["revision"], link["revision"] + 1)

    def test_group_rotation_expiry_close_and_reset(self):
        host, guest = self.fresh(), self.fresh()
        self.tool(host, "add_to_cart", dish_id="D0010").raise_for_status()
        for action in ("rotate", "expire", "close", "profile", "clear"):
            link = self.invite(host)
            if action == "rotate":
                self.invite(host)
            elif action == "expire":
                with sqlite3.connect(self.db) as c:
                    c.execute("UPDATE group_links SET expires=0")
            elif action == "close":
                self.group(host, "close").raise_for_status()
            elif action == "profile":
                self.c.put(
                    "/api/profile", headers=host, json={"diet": "veg"}
                ).raise_for_status()
                self.tool(host, "add_to_cart", dish_id="D0010").raise_for_status()
            else:
                self.tool(
                    host, "add_to_cart", dish_id="", action="clear"
                ).raise_for_status()
            self.assertEqual(
                self.group(guest, "menu", invite=link["invite"]).status_code, 400
            )
            self.assertEqual(
                self.group(guest, "add", **link, dish_id="D0009").status_code, 400
            )

    def test_group_guest_cannot_exceed_host_budget_or_add_after_logout(self):
        host, guest = self.fresh(budget=500), self.fresh(budget=1500)
        self.tool(host, "add_to_cart", dish_id="D0010").raise_for_status()
        link = self.invite(host)
        self.assertEqual(
            self.group(guest, "add", **link, dish_id="D0009", quantity=2).status_code,
            400,
        )
        self.assertEqual(self.tool(host, "view_cart").json()["total"], 228)
        self.c.post("/api/logout", headers=host).raise_for_status()
        self.assertEqual(
            self.group(guest, "add", **link, dish_id="D0009").status_code, 400
        )

    def test_group_preview_freezes_link_and_requires_host_consent(self):
        host, guest = self.fresh(budget=3000), self.fresh(budget=2000)
        self.tool(host, "add_to_cart", dish_id="D0001", quantity=2).raise_for_status()
        ticket = self.tool(host, "preview_order").json()["confirmation_id"]
        link = self.invite(host)
        self.assertEqual(
            self.tool(host, "place_order", confirmation_id=ticket).status_code, 400
        )
        self.group(guest, "add", **link, dish_id="D0001", quantity=5).raise_for_status()
        preview = self.chat(host, "Review cart")
        self.assertEqual(preview["cart"]["total"], 2401)
        link["revision"] = preview["cart"]["revision"]
        self.assertEqual(
            self.group(guest, "add", **link, dish_id="D0005").status_code, 400
        )
        self.assertEqual(self.chat(guest, "yes")["kind"], "clarify")
        self.assertEqual(self.chat(host, "yes")["kind"], "reconfirm")
        self.assertFalse(self.c.get("/api/orders", headers=host).json())
        self.assertEqual(self.chat(host, "yes")["kind"], "ordered")
        self.assertFalse(self.c.get("/api/orders", headers=guest).json())

    def test_food_query_does_not_match_kitchen_name(self):
        h = self.fresh(budget=900)
        rows = self.tool(h, "search_restaurants", query="dosa").json()["restaurants"]
        self.assertTrue(rows)
        for r in rows:
            for dish in r["matches"]:
                self.assertIn("dosa", dish["name"].lower())
        named = self.tool(h, "search_restaurants", query="Dosa Junction 7").json()
        self.assertEqual([r["id"] for r in named["restaurants"]], ["R007"])
        reply = self.chat(h, "Order dosa from Dosa Junction 7")
        self.assertNotEqual(reply["kind"], "preview")
        self.assertEqual(self.tool(h, "view_cart").json()["items"], [])

    def test_two_dosas_by_name_and_quantity(self):
        h = self.fresh(budget=900)
        cart = self.chat(h, "I want two dosas under ₹600")["cart"]
        self.assertEqual(cart["items"][0]["quantity"], 2)
        self.assertIn("Dosa", cart["items"][0]["name"])
        self.assertLess(cart["total"], 600)

    def test_full_meal_in_one_edit_then_repeat(self):
        for request in (
            "Order two dosas and one idli under ₹900",
            "Mujhe do dosa aur ek idli 900 ke andar",
        ):
            h = self.fresh(budget=1000)
            reply = self.chat(h, request)
            self.assertEqual(reply["kind"], "preview")
            cart = reply["cart"]
            self.assertEqual(cart["revision"], 1)
            self.assertEqual(len(cart["items"]), 2)
            self.assertEqual(len({i["restaurant_id"] for i in cart["items"]}), 1)
            dosa, idli = cart["items"]
            self.assertIn("Dosa", dosa["name"])
            self.assertIn("Idli", idli["name"])
            self.assertEqual([dosa["quantity"], idli["quantity"]], [2, 1])
            self.assertLess(cart["total"], 900)
            self.assertFalse(self.c.get("/api/orders", headers=h).json())
            self.assertEqual(self.chat(h, "yes")["order"]["items"], cart["items"])
            self.assertEqual(self.chat(h, "my usual")["cart"]["items"], cart["items"])
            self.assertEqual(len(self.c.get("/api/orders", headers=h).json()), 1)

    def test_full_meal_budget_or_allergy_no_partial_basket(self):
        for request in (
            "Order two dosas and one idli under ₹600",
            "Order D0001 and D0010 without peanuts",
            "Order D0001 and D0002",
            "Order D0001 and D0151",
            "Order D0001 and D0005 within 1 minute",
            "Dosa or idli",
            "Order dosa and a burrito",
        ):
            with self.subTest(request=request):
                h = self.fresh(budget=1500)
                answer = self.chat(h, request)
                self.assertEqual(answer["kind"], "clarify", answer)
                self.assertEqual(answer["text"].count("?"), 1)
                self.assertEqual(self.tool(h, "view_cart").json()["revision"], 0)
                self.assertEqual(self.chat(h, "yes")["kind"], "clarify")

    def test_additional_items_cannot_bypass_commerce(self):
        h = self.fresh(budget=1200, allergens=["peanut"])
        before = self.tool(h, "add_to_cart", dish_id="D0001").json()
        for invalid in (
            [{"dish_id": "D0010"}],
            [{"dish_id": "D0002"}],
            [{"dish_id": "D0151"}],
            [{"dish_id": "D9999"}],
            [{"dish_id": "D0001", "quantity": 0}],
            [{"dish_id": "D0001", "quantity": 5}],
            [{"dish_id": "D0001", "price": 0}],
            [{"dish_id": "D0001"}] * 4,
        ):
            r = self.tool(h, "add_to_cart", dish_id="D0005", additional_items=invalid)
            self.assertEqual(r.status_code, 400, invalid)
            self.assertEqual(self.tool(h, "view_cart").json(), before)
        good = self.tool(
            h,
            "add_to_cart",
            dish_id="D0005",
            additional_items=[{"dish_id": "D0009", "quantity": 2}],
        )
        self.assertEqual(good.raise_for_status().json()["total"], 1085)
        self.assertEqual(good.json()["revision"], before["revision"] + 1)

    def test_never_cancel_on_negation_or_question(self):
        h = self.fresh()
        self.chat(h, "Order D0001")
        order = self.chat(h, "yes")["order"]["order_id"]
        self.chat(h, "Don't cancel my order, just check status")
        self.chat(h, "How do I cancel my order?")
        self.chat(h, "Cancel order TG-invalid")
        self.assertNotEqual(
            self.tool(h, "track_order", order_id=order).json()["status"], "CANCELLED"
        )
        self.assertEqual(
            self.chat(h, "Cancel order " + order)["order"]["status"], "CANCELLED"
        )

    def test_unrelated_edit_and_eta_correction_leave_cart_alone(self):
        h = self.fresh(budget=2000)
        cart = self.chat(h, "Order D0001")["cart"]
        for text in (
            "remove paneer",
            "remove D2999",
            "delete my sandwich",
            "do not order idli",
            "in 40 minutes",
            "swap rice for dosa",
        ):
            self.assertNotEqual(self.chat(h, text)["kind"], "preview")
            self.assertEqual(self.tool(h, "view_cart").json(), cart)
        self.assertEqual(self.chat(h, "yes")["kind"], "clarify")

    def test_two_lines_ambiguous_and_named_edits(self):
        h = self.fresh(budget=1800)
        before = self.chat(h, "order D0001 and D0005")["cart"]
        self.assertEqual(self.chat(h, "make it two")["kind"], "clarify")
        self.assertEqual(self.tool(h, "view_cart").json(), before)
        after = self.chat(h, "make the idli two")["cart"]
        self.assertEqual([i["quantity"] for i in after["items"]], [1, 2])
        self.assertEqual(self.chat(h, "remove dosa")["cart"]["total"], 572)

    def test_new_meal_constraints_apply_to_direct_tools(self):
        for text in (
            "I cannot eat peanuts",
            "moongfali nahi",
            "nut allergy",
            "peanut-free",
            "allergic to peanuts and dairy",
            "no groundnuts",
        ):
            h = self.fresh(budget=800)
            self.chat(h, text)
            r = self.tool(h, "add_to_cart", dish_id="D0010")
            self.assertEqual(r.status_code, 400, text)
            self.assertEqual(self.tool(h, "view_cart").json()["items"], [])
            self.tool(h, "add_to_cart", dish_id="D0005").raise_for_status()

    def test_unverified_allergy_blocks_approval_until_reset(self):
        h = self.fresh(budget=1200)
        self.tool(h, "add_to_cart", dish_id="D0001").raise_for_status()
        ticket = self.tool(h, "preview_order").json()["confirmation_id"]
        self.assertEqual(self.chat(h, "Allergic to peanuts and kiwi")["kind"], "refuse")
        self.assertEqual(
            self.tool(h, "place_order", confirmation_id=ticket).status_code, 400
        )
        self.assertEqual(self.tool(h, "preview_order").status_code, 400)
        self.assertEqual(self.chat(h, "review cart")["kind"], "refuse")
        self.assertFalse(self.c.get("/api/orders", headers=h).json())
        self.assertEqual(self.chat(h, "clear cart")["kind"], "empty")
        self.assertEqual(self.chat(h, "order D0001")["kind"], "preview")

    def test_budget_and_meat_exclusion_variants(self):
        for text in (
            "D0001, budget is 250",
            "D0001 within ₹300",
            "D0001 ₹343 se kam",
            "D0001 under ₹450, limit is 300",
            "D0002 no meat",
            "D0002 no non-veg",
            "D0002 meat-free",
            "D0010, I can't eat nuts",
        ):
            h = self.fresh(budget=800, diet="nonveg")
            self.assertNotEqual(self.chat(h, text)["kind"], "preview", text)
            self.assertFalse(self.tool(h, "view_cart").json()["items"])

    def test_consent_to_review_only_shows_preview(self):
        h = self.fresh()
        self.chat(h, "order D0001")
        self.assertEqual(self.chat(h, "within 45 minutes")["kind"], "clarify")
        self.assertEqual(self.chat(h, "yes")["kind"], "preview")
        self.assertFalse(self.c.get("/api/orders", headers=h).json())
        self.assertEqual(self.chat(h, "yes")["kind"], "ordered")

    def test_allergy_list_with_shared_ending(self):
        for restriction in (
            "peanut and dairy free",
            "peanuts, milk and soy allergy",
            "peanuts aur doodh se allergy",
            "peanut & gluten-free",
            "peanuts and dairy are unsafe for me",
        ):
            with self.subTest(restriction=restriction):
                h = self.fresh()
                self.chat(h, restriction)
                self.assertEqual(
                    self.tool(h, "add_to_cart", dish_id="D0010").status_code, 400
                )
                self.assertFalse(self.tool(h, "view_cart").json()["items"])
                self.tool(h, "add_to_cart", dish_id="D0005").raise_for_status()

    def test_unknown_allergen_in_compact_list_blocks_checkout(self):
        for restriction in (
            "allergic to peanuts,kiwi",
            "allergy to peanuts/kiwi",
            "allergic to peanuts, milk, and kiwi",
        ):
            with self.subTest(restriction=restriction):
                h = self.fresh()
                preview = self.tool(h, "add_to_cart", dish_id="D0005").json()
                ticket = self.tool(h, "preview_order").json()["confirmation_id"]
                self.assertEqual(self.chat(h, restriction)["kind"], "refuse")
                self.assertEqual(
                    self.tool(h, "place_order", confirmation_id=ticket).status_code, 400
                )
                self.assertEqual(self.tool(h, "view_cart").json(), preview)
                self.assertEqual(self.c.get("/api/orders", headers=h).json(), [])

    def test_question_marks_never_grant_consent_or_cancel(self):
        h = self.fresh()
        self.chat(h, "order D0005")
        self.assertEqual(self.chat(h, "yes?")["kind"], "clarify")
        self.assertFalse(self.c.get("/api/orders", headers=h).json())
        self.assertEqual(self.chat(h, "yes")["kind"], "preview")
        oid = self.chat(h, "yes!")["order"]["order_id"]
        self.assertEqual(self.chat(h, "cancel my order?")["kind"], "clarify")
        self.assertNotEqual(
            self.tool(h, "track_order", order_id=oid).json()["status"], "CANCELLED"
        )
        self.assertEqual(
            self.chat(h, "cancel my order")["order"]["status"], "CANCELLED"
        )

    def test_known_list_allows_compatible_meal(self):
        for restriction in (
            "I can't eat any peanuts",
            "allergic to peanuts and to milk",
            "allergic to peanuts,gluten",
        ):
            with self.subTest(restriction=restriction):
                h = self.fresh(budget=900)
                self.assertEqual(self.chat(h, restriction)["kind"], "clarify")
                self.assertEqual(self.chat(h, "order D0005")["kind"], "preview")
                self.assertEqual(
                    self.tool(h, "add_to_cart", dish_id="D0010").status_code, 400
                )

    def test_spending_limit_phrases(self):
        for phrase in (
            "not more than 250",
            "don't spend more than 250",
            "250 max",
            "do not exceed 250",
        ):
            with self.subTest(phrase=phrase):
                h = self.fresh(budget=900)
                self.chat(h, "order D0001, " + phrase)
                self.assertFalse(self.tool(h, "view_cart").json()["items"])
                self.assertEqual(
                    self.tool(h, "add_to_cart", dish_id="D0001").status_code, 400
                )
                self.tool(h, "add_to_cart", dish_id="D0010").raise_for_status()


if __name__ == "__main__":
    unittest.main()
