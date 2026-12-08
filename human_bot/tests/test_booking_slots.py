"""Booking slots from a real QA run (2026-11-28): latest phone / name wins, refusals are not names, full time slot,
walk-in, alphanumeric models, general service kept, robust name and phone capture.
    python -m pytest human_bot/tests/test_booking_slots.py -q"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from crm.service_request import _phone_in, collect, corrected_name, summary_line  # noqa: E402


def turns(*texts):
    return [{"role": "user" if i % 2 == 0 else "assistant", "text": t} for i, t in enumerate(texts)]


def answer(text, question="Aapka naam kya hai?"):
    return collect([{"role": "assistant", "text": question}, {"role": "user", "text": text}])


# ------------------------------------------------------------------ 1. phone correction
def test_latest_phone_wins():
    s = collect(turns("brake service karwani hai", "Aapka mobile number?", "9876500009",
                      "9 8 7 6 5 0 0 0 0 9, sahi hai?", "nahi, number galat bola, 9876500002 hai"))
    assert s["phone"] == "9876500002"


# ------------------------------------------------------------------ 2. name correction replaces
@pytest.mark.parametrize("text", ["naam galat hai, Rahul hai, Rohit nahi", "my name is Rahul, not Rohit", "nahi, Rahul hai",
                                  "Rahul hai, Rohit nahi"])
def test_corrected_name_replaces(text):
    assert corrected_name(text) == "Rahul"
    s = collect(turns("service", "Aapka naam kya hai?", "Rohit", "Rohit ji, main yeh request bhej doon?", text))
    assert s["name"] == "Rahul"


@pytest.mark.parametrize("text", ["nahi, cancel karo", "nahi ruko", "haan ji bhej do", "nahi, number galat hai"])
def test_reply_to_readback_keeps_the_name(text):
    s = collect(turns("service", "Aapka naam kya hai?", "Rohit", "Rohit ji, main yeh request bhej doon?", text))
    assert s["name"] == "Rohit"


# ------------------------------------------------------------------ 3. refusal is not a name
def test_phone_refusal_is_not_a_name():
    s = collect(turns("service karwani hai", "Aapka mobile number bata dijiye", "main phone number share nahi karunga",
                      "Theek hai ji.", "theek hai 9876500004", "Aapka naam kya hai?", "Pooja"))
    assert s["phone"] == "9876500004" and s["name"] == "Pooja"


# ------------------------------------------------------------------ 4. when: day + part of day + clock
@pytest.mark.parametrize("text,when", [("kal subah 10 baje", "kal subah 10 baje"), ("Saturday 3 pm", "saturday 3 pm"),
                                       ("parso shaam 5 baje", "parso shaam 5 baje"), ("tomorrow 11am", "tomorrow 11am"),
                                       ("kal aa jaunga", "kal")])
def test_when_keeps_the_whole_slot(text, when):
    assert collect(turns(text))["when"] == when


def test_latest_when_wins():
    assert collect(turns("kal subah", "theek hai", "nahi, parso shaam 5 baje"))["when"] == "parso shaam 5 baje"


# ------------------------------------------------------------------ 5. walk-in / pickup
@pytest.mark.parametrize("text,pickup", [("I will walk in", "no"), ("main khud aa jaunga", "no"), ("workshop aa jaunga", "no"),
                                         ("pickup nahi chahiye", "no"), ("pickup chahiye", "yes"), ("ghar se le jao", "yes")])
def test_pickup(text, pickup):
    assert collect(turns(text)).get("pickup") == pickup


def test_walk_in_is_not_a_name():
    assert "name" not in collect(turns("main khud aa jaunga"))


# ------------------------------------------------------------------ 6. models
@pytest.mark.parametrize("text,car", [("Mahindra XUV500 hai", "XUV500"), ("meri XUV700 hai", "XUV700"), ("Scorpio-N hai", "Scorpio-N"),
                                      ("scorpio n hai", "Scorpio N"), ("Thar hai", "Thar"), ("i20 N Line hai", "i20 N Line"),
                                      ("Grand Vitara hai", "Grand Vitara"), ("meri creta ka ac", "Creta"),
                                      ("Mahindra XUV900 hai", "Mahindra XUV900"), ("mahindra hai", "Mahindra")])
def test_model_capture(text, car):
    assert collect(turns(text))["car"] == car


# ------------------------------------------------------------------ 7. general service kept
def test_general_service_kept_with_problem():
    s = collect(turns("Mujhe general service book karni hai, brakes se awaaz bhi aa rahi hai"))
    assert s["problem"] == "periodic service" and s["also"] == "brakes and clutch work"
    assert "periodic service + brakes and clutch work" in summary_line(s)
    assert collect(turns("AC service karwani hai"))["problem"] == "AC repair"   # "service" alone is not general service


# ------------------------------------------------------------------ 8. registration at the phone step
def test_registration_at_phone_step():
    s = collect(turns("service", "Aapka mobile number bata dijiye", "HR26 DK 7788"))
    assert s["registration"] == "HR26DK7788" and "phone" not in s


# ------------------------------------------------------------------ names, said any way
NAMES = [("mera naam Pooja hai", "Pooja"), ("naam Pooja hai", "Pooja"), ("nam pooja h", "Pooja"), ("Pooja bol rahi hoon", "Pooja"),
         ("main Amit", "Amit"), ("main Amit bol raha hoon", "Amit"), ("naam toh Suresh hai", "Suresh"),
         ("Suresh naam hai mera", "Suresh"), ("myself Rakesh", "Rakesh"), ("I am Rakesh", "Rakesh"),
         ("this is Neeraj Gupta", "Neeraj Gupta"), ("call me Raj", "Raj"), ("my name is Mohd Imran", "Mohd Imran"),
         ("मेरा नाम पूजा है", "पूजा"), ("नाम राहुल है", "राहुल"), ("A beh, vina hai. Nam vina hai.", "Vina")]
BARE = [("Pooja", "Pooja"), ("pooja sharma", "Pooja Sharma"), ("ji, Amit", "Amit"), ("ji Amit hai", "Amit"),
        ("haan ji, Suresh Kumar", "Suresh Kumar"), ("it's Simran", "Simran"), ("पूजा", "पूजा"), ("Veena. Veena.", "Veena"),
        ("Rahul, 9876500011", "Rahul")]
NOT_NAMES = ["naam kya hai", "naam galat hai", "nahi batana", "phone number share nahi karunga", "baad mein bataunga",
             "kya charges hain?", "meri car swift hai", "ok", "haan ji", "theek hai", "I am in Gurgaon", "main Gurgaon se hoon",
             "main service karwana chahta hoon"]


@pytest.mark.parametrize("text,name", NAMES)
def test_name_phrase_anywhere(text, name):
    assert collect(turns(text)).get("name") == name
    assert answer(text).get("name") == name


@pytest.mark.parametrize("text,name", BARE)
def test_bare_name_after_the_question(text, name):
    assert answer(text).get("name") == name


@pytest.mark.parametrize("text", NOT_NAMES)
def test_not_a_name(text):
    assert "name" not in collect(turns(text))
    assert "name" not in answer(text)


def test_name_with_phone_after_the_number_question():
    s = answer("Rahul, 9876500011", question="Aapka mobile number bata dijiye")
    assert s["name"] == "Rahul" and s["phone"] == "9876500011"


# ------------------------------------------------------------------ phone, said any way
PHONES = [("98765 43210", "9876543210"), ("9876 543 210", "9876543210"), ("9-8-7-6-5-4-3-2-1-0", "9876543210"),
          ("+91 98765 43210", "9876543210"), ("919876543210", "9876543210"), ("09876543210", "9876543210"),
          ("nau aath double saat chhe paanch chaar teen do ek", "9877654321"),
          ("mera number nine eight seven six five four three two one zero hai", "9876543210"),
          ("nau aath saat chhe paanch chaar teen do ek shunya", "9876543210"),
          ("nine eight triple seven six five four three two", "9877765432"),
          ("९८७६५४३२१०", "9876543210"), ("नौ आठ सात छह पांच चार तीन दो एक शून्य", "9876543210"),
          ("98 76 five four 3210", "9876543210"), ("number de do 9876543210", "9876543210"),
          ("pehle 9876500009 bola, sahi 9876500002 hai", "9876500002")]
NOT_PHONES = ["number de do", "haan de do bhai", "do baje aaunga, ek minute", "12345 67890", "98765 4321",
              "shunya nau aath saat", "DL 01 AB 1234", "sifar nau aath saat chhe paanch chaar teen do ek", "kal 10 baje 2 log"]


@pytest.mark.parametrize("text,phone", PHONES)
def test_phone_forms(text, phone):
    assert _phone_in(text) == phone
    assert collect(turns(text)).get("phone") == phone


@pytest.mark.parametrize("text", NOT_PHONES)
def test_not_a_phone(text):
    assert _phone_in(text) == ""
    assert "phone" not in collect(turns(text))
