"""A question about another topic, right after a car was talked about (real calls 2026-12-16): never that car's introduction again."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_need_20261216 as N  # noqa: E402


def talk(*turns):
    b = N.Base()
    s, out = b.session(), None
    for q in turns:
        out = b.ask(s, q, q)
    return out


@pytest.mark.parametrize("q,want", [
    ("Dwarka", "Dwarka showroom"), ("main Rohini se hoon", "Shalimar"), ("sabse sasti", "Glanza"), ("sabse mehngi kaunsi hai", "Land Cruiser"),
    ("ab service ke baare me batao", "Scheduled Maintenance"), ("claim", "claim"), ("7 seater chahiye", "Rumion"), ("bodyshop", "bodyshop"),
    ("warranty", "1 lakh km"), ("kitne ki padegi", "Taisor"), ("iske baare mein batao", "Taisor")])
def test_topic_after_a_car(q, want):
    assert want in talk("Taisor ka price kya hai", q)["answer"]


@pytest.mark.parametrize("q", ["periodic service", "express service", "oil change", "pickup drop", "accessories", "timing", "top model", "thank you"])
def test_no_introduction_again(q):
    assert "Test drive book karun" not in talk("Taisor ka price kya hai", q)["answer"]


def test_service_talk_keeps_its_topic():
    assert "Service ka kharcha" in talk("Meri car ki service karwani hai.", "periodic service", "kitna kharcha aayega")["answer"]
    assert "Moti Nagar" in talk("ab service ke baare me batao", "periodic service")["answer"]


def test_car_of_an_insurance_request():
    a = talk("Insurance renew karwana hai", "Glanza hai")["answer"]
    assert "naam" in a and "est drive" not in a
    assert "6.46" in talk("Insurance renew karwana hai", "Glanza ka price kya hai")["answer"]


def test_periodic_service_is_read_back_once():
    from llm import popup
    s = N.Base().session()
    v = ("Scheduled Maintenance (periodic service)",) * 2
    assert popup._said("service", v, "Amit ji, periodic service, Innova Crysta, Moti Nagar service centre. Kya ye details sahi hain?")
    assert not popup._said("service", v, "Amit ji, body paint, Innova Crysta. Kya ye details sahi hain?")
    line = popup.read_back("service", {"service": v, "model": "crysta", "showroom": "Moti Nagar service centre", "name": "Amit", "phone": "9876500013"}, False)
    assert line.count("service centre") == 1 and s


def test_backup_mode_answers_the_range_inside_a_request():
    b = N.Base()
    for q, want in (("hybrid gaadi kaunsi hai", "Hyryder"), ("sabse sasti Toyota", "Glanza"), ("New car kon kon sa h", "Rumion"), ("7 seater kaunsi hai", "Rumion")):
        _, r = b.chained("service ka kharcha", "Fortuner ka engine", q)
        assert want in r.line, (q, r.line)
    _, r = b.chained("Meri car ki service karwani hai", "periodic service", "Moti Nagar")      # the booking itself goes on as before
    assert "hybrid" not in r.line and "?" in r.line


def test_selling_after_a_service_talk():
    assert "U-Trust" in N.Base().chained("ab service ke baare me batao", "purani car bechni hai")[1].line
