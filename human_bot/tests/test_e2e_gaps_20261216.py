"""Full test 2026-12-16: answered from the data / website instead of "confirm karna padega" or another topic."""
import pytest

from llm import toyota as t

CASES = [("Sabse mehngi Toyota kaunsi hai?", "Land Cruiser 300"), ("most expensive toyota", "Land Cruiser 300"), ("U-Trust kya hai", "used car"), ("second hand Innova hai", "U-Trust outlets"),
         ("used cars milti hain kya", "U-Trust outlets"), ("test drive ghar par ho sakti hai kya", "doorstep"), ("pickup drop milta hai kya", "20 kilometre"), ("hybrid battery ki warranty", "8 saal"),
         ("automatic car 10 lakh ke andar", "AMT"), ("Fortuner ka engine", " ya ")]


@pytest.mark.parametrize("q,must", CASES)
def test_gap(q, must):
    r = t.info_answer(q, False, t.find_models(q))
    assert r and must in r.line, (q, r and r.line)


def test_automatic_fits_budget():
    line = t.info_answer("automatic car 10 lakh ke andar", False, []).line
    for m in t.data().models:
        for n, p in t.data().model_prices(m["model_key"]):
            if f"{t.short_name(m['model_key'])} {n} " in line:
                assert p <= 1_000_000
    assert "Rumion" not in line                     # its automatics start at 12.05 lakh


@pytest.mark.parametrize("q", ["purani car bechni hai", "meri second hand Innova hai bechni hai", "exchange mein purani gaadi dena hai", "Moti Nagar mein pickup drop hai kya",
                               "U-Trust Shalimar ka address", "Glanza automatic milegi", "test drive book karni hai", "warranty kitni milti hai"])
def test_untouched(q):
    assert t.gap_answer(q, t.norm(q), t.find_models(q), False) is None


def test_no_internal_words():
    r = t.info_answer("Dwarka showroom ka number", False, [])
    assert "API" not in r.line and "AI call" not in r.line


@pytest.mark.parametrize("q,car", [("Sabse sasti Toyota car kaunsi hai?", "Glanza"), ("sabse sasti 7 seater", "Rumion"), ("cheapest SUV", "Taisor"), ("sabse sasti automatic", "Glanza S AMT")])
def test_cheapest(q, car):
    r = t.info_answer(q, False, t.find_models(q))
    assert car in r.line.split(" hai,")[0]


def test_cheapest_inside_the_need_talk():
    """Real call: after "Aapka budget aur family size kya hai?" it was taken as a step of the need talk and got "budget kitna hai?"."""
    class S:
        transcript = [{"role": "user", "text": "Mujhe nayi car leni hai"}, {"role": "assistant", "text": "Aapka budget lagbhag kitna hai?"},
                      {"role": "user", "text": "Sabse sasti Toyota car kaunsi hai?"}]
    assert t.need_said(S(), "Sabse sasti Toyota car kaunsi hai?", "Sabse sasti Toyota car kaunsi hai?", False) is None


@pytest.mark.parametrize("last", ["dono mein se best kaunsi hai", "dono me se kaunsi lu", "which one is better", "inme se best"])
def test_best_of_the_two_is_one_car(last):
    class S:
        transcript: list = []
    s = S()
    s.transcript = []
    for u in ["Mujhe nayi car leni hai.", "family ke liye", "10 se 15 lakh", "5 seater", "petrol", last]:
        s.transcript.append({"role": "user", "text": u})
        r = t.need_said(s, u, u, False)
        s.transcript.append({"role": "assistant", "text": r.line})
    assert "Hyryder" in r.line and "Taisor" not in r.line


def test_cost_question_keeps_the_service_topic():
    from server import app
    talk = [{"role": "user", "text": x} for x in ("Meri car ki service karwani hai.", "periodic service", "pickup drop milta hai kya")]
    q = app.rt_topic("kitna kharcha aayega", talk)
    assert t.info_answer(q, False, []).kind == "service_price"
    assert app.rt_topic("kitna kharcha aayega", [{"role": "user", "text": "Glanza leni hai"}]) == "kitna kharcha aayega"
    assert app.rt_topic("Glanza kitne ki hai", talk) == "Glanza kitne ki hai"


@pytest.mark.parametrize("q,word,price", [("hybrid cars kaunsi hain", "hybrid", "16.77"), ("CNG gaadi kaunsi hai", "cng", None), ("diesel mein kya kya hai", "diesel", "19.18"), ("electric car hai kya", "electric", "23.6")])
def test_fuel_lineup_price_is_of_that_fuel(q, word, price):
    line = t.info_answer(q, False, []).line
    if price is None:
        price = t.rupees(t.fuel_from("glanza", "cng")[0], False).split()[0]
        assert price != "6.46"
    assert price in line and "10.99" not in line and "6.46" not in line


def test_lakh_words():
    assert t.lakh_words("3 Years / 1,00,000 km, 5 Years / 2,20,000 km") == "3 Years / 1 lakh km, 5 Years / 2.2 lakh km"
    assert t.lakh_words("EMI 16,699, price 12,63,500") == "EMI 16,699, price 12,63,500"


def test_cheapest_after_her_budget_question():
    class S:
        transcript = [{"role": "user", "text": "New car kon kon sa h?"}, {"role": "assistant", "text": "13 models hain. Aapka budget aur family size kya hai?"},
                      {"role": "user", "text": "Sabse sasti Toyota car kaunsi hai?"}]
    assert t.need_turn(S(), "Sabse sasti Toyota car kaunsi hai?", False) is None
