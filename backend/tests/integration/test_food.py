"""Questions about the mess menu and the canteens. The canteen site is replaced, so no test calls it."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app.core.config import get_settings
from app.core.redis import get_redis
from app.models import CampusChunk, Document
from app.services import food_service
from tests.integration.test_answers import ADMIN, CSE, ask, pdf, ready

INDIA = timezone(timedelta(hours=5, minutes=30))
NOON = datetime(2026, 12, 26, 12, 0, tzinfo=INDIA)


def row(name, price, ready=True, category="Main Course", veg=1, **more):
    state = {"is_available": int(ready), "availability": "AVAILABLE" if ready else "SOLD_OUT"}
    about = {"item_name": name, "price": price, "category_name": category, "counter_name": "COUNTER 1A", "is_veg": veg}
    return about | state | more


PAGES = {
    "SOPANAM": [row("Chicken Biriyani Full", 170, veg=0), row("Parotta", 20), row("Sundal", 12, category="Snacks")],
    "PRASADA": [row("Dosa", 20, ready=False), row("KitKat | <b>x</b>", 25, category="Chocolate")],
    "SAMUDRA": [row("Egg Dosa", 50, veg=0), row("Tea", 15, category="Hot Drinks"), row("Hidden", 5, visible_online=0)],
}


def page(name):
    about = {"opening_time": "8:00:00", "closing_time": "20:00:00", "phone": "123", "description": "ASB Canteen"}
    return {"canteen_info": about, "items": PAGES[name]}


@pytest.fixture
def site(monkeypatch):
    calls = []

    def download(name):
        calls.append(name)
        return page(name)

    monkeypatch.setattr(get_settings(), "canteen_site", "https://canteen.test")
    monkeypatch.setattr(food_service, "_download", download)
    return calls


async def said(message, now=NOON, previous=None):
    found = await food_service._canteens(message, previous, now)
    return found and (found.direct or found.missing or found.ask)


async def test_where_a_dish_is_sold(site):
    text = await said("in which canteen is porotta available")
    assert (
        "available now at **Sopanam**" in text
        and "| Parotta | Sopanam [1] | Available | \u20b920 | Counter 1A |" in text
    )
    assert "Sopanam" in await said("biryani")
    assert "Sopanam" in await said("where can i get chicken biriyni in canteen")
    dosa = await said("where can i get dosa")
    assert dosa.index("Egg Dosa") < dosa.index("| Dosa | Prasada") and "Sold out" in dosa
    assert len(site) == 3  # Read once, then shared.


async def test_a_dish_nobody_sells(site):
    assert "None of the campus canteens lists sushi" in await said("is there sushi in canteen")
    assert (await said("how much is masala dosa")).startswith("No canteen lists masala dosa. The closest")


async def test_prices_kinds_and_places(site):
    cheap = await said("food under 25 in canteen")
    assert "Parotta" in cheap and "Biriyani" not in cheap
    meat = await said("non veg items in canteen")
    assert "Biriyani" in meat and "Parotta" not in meat
    assert "8:00 AM to 8:00 PM" in await said("canteen timings")
    everywhere = await said("canteen menu")
    assert everywhere.startswith("These items are available now at") and "Hidden" not in everywhere
    assert "Hidden" not in await said("what is available in samudra")
    follow = await said("what about samudra?", previous={"tool": "canteen", "food": "Dosa"})
    assert "Egg Dosa" in follow and "Prasada" not in follow


async def test_a_closed_canteen_is_not_called_available(site):
    late = NOON.replace(hour=22)
    text = await said("where can i get porotta", late)
    assert "canteens are closed now" in text and "Available" not in text
    assert "| Closed |" in await said("canteen timings", late)


async def test_text_from_the_site_cannot_change_the_answer(site):
    text = await said("is kitkat available in canteen")
    assert "KitKat b x /b" in text and "<b>" not in text


@pytest.mark.parametrize(
    "message",
    [
        "is velraj t available at friday slot 4?",
        "where can i get bonafide certificate",
        "is the library available on sunday",
        "how much is hostel fee",
        "canteen committee members",
        "dress code",
    ],
)
async def test_other_questions_are_left_alone(site, message):
    assert await said(message) is None


async def test_an_older_copy_stands_in_when_the_site_is_down(site, monkeypatch):
    await said("biryani")

    def down(name):
        raise TimeoutError

    monkeypatch.setattr(food_service, "_download", down)
    text = await said("biryani", NOON + timedelta(hours=1))
    assert "isn't answering right now, so this is from 12:00 PM" in text
    await get_redis().flushdb()
    assert "isn't answering" in await said("canteen timings")


async def test_the_answer_links_to_the_canteen_site(client, sign_in, site, monkeypatch):
    monkeypatch.setattr(food_service.Canteen, "is_open", lambda *_: True)
    reply = await ask(client, await sign_in(CSE), "which canteen has tea")
    assert "Samudra" in reply["answer"] and reply["confidence"] == "high"
    source = reply["citations"][0]
    assert source["live"] and source["source_url"] == "https://canteen.test/cb/canteens"


MENU = """Hostel mess menu
Monday | Breakfast: Appam + Egg Roast+Bread | Lunch: Chapathi + Dhal fry | Dinner: Veg Pulao / Variety dosa /
Wednesday | Breakfast: Puttu | Lunch: Rice | Dinner: Porotta + Paneer kuruma"""


async def test_the_mess_menu(client, sign_in, db):
    admin = await sign_in(ADMIN)
    page = pdf(["Mess menu"])
    document_id = await ready(client, admin, page, doc_type="campus", title="Hostel mess menu 2025")
    await db.execute(update(Document).where(Document.id == document_id).values(metadata_json={"category": "mess_menu"}))
    await db.execute(update(CampusChunk).where(CampusChunk.document_id == document_id).values(content=MENU))
    await db.commit()
    student = await sign_in(CSE)

    async def answer(message):
        reply = await ask(client, student, message)
        return reply["answer"] or reply["abstention_reason"]

    dinner = await answer("what is for dinner on monday")
    assert "Veg Pulao / Variety dosa" in dinner and "Appam" not in dinner and "2025 mess menu" in dinner
    assert "Appam, Egg Roast, Bread" in await answer("monday mess menu")
    in_one = await answer("what is for dinner on monday in gargi bhavanam mess")
    assert "same in all hostels" in await answer("is the monday mess menu same for all hostels")
    assert "Veg Pulao" in in_one and "same in all hostels" in in_one and "same in all" not in dinner
    assert "Wednesday dinner" in await answer("which day is parotta in mess")
    assert "lists no pizza" in await answer("is there pizza in the mess")
    assert "| Wednesday | Puttu | Rice |" in await answer("full mess menu")
    assert "doesn't list snacks" in await answer("monday snacks in mess")
