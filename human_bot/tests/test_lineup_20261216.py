"""Owner 2026-12-16: "New car kaun kaun si hai?" ended in "team se confirm karke bataungi ... callback". Any wording of "which cars" = the whole list."""
import pytest

from llm import toyota as t

ASKS = ["New car kaun kaun si hai?", "New car kon kon sa h?", "Kaun kaun si gaadi hai?", "Toyota mein konsi cars available hain?", "Aapke paas kaun kaun se models hain?",
        "Toyota ki sabhi cars batao.", "What cars do you have?", "Which Toyota models are available?", "Kon kon car h apke pas", "Kon kon sa car h apke pass",
        "Nayi gaadi kaun si hai aapke paas?", "gadiyon ke naam batao", "Show me your cars", "Tell me about your new cars", "Toyota ke naye model kaun se hain",
        "car list dikhao", "nayi car me kya kya hai", "kitni gaadiyan hain aapke paas", "saari gaadiyan dikhao", "website me kon kon sa car h", "which new cars are available",
        "list all Toyota cars", "टोयोटा की सारी गाड़ियां बताओ", "आपके पास कौन कौन सी गाड़ी है", "नई कार कौन सी है आपके पास", "सभी कारों के नाम बताइए", "How many cars are you selling?"]
NOT = ["Car ki price list dikhao", "Glanza ke kaun kaun se colour hain", "kaun kaun se showroom hain", "Which car should I buy?", "kaunsi gaadi achhi hai family ke liye",
       "sabse sasti gaadi kaunsi hai", "meri gaadi kharab hai", "purani car kaun kaun si hai", "used cars dikhao", "which car is best for highway", "kon kon sa service h",
       "10 lakh mein kaun si car milegi", "saari gaadiyon ki service karte ho kya", "CNG car list", "what documents do I need for a car loan", "my car is not starting",
       "Hyundai ki kaun si gaadi hai aapke paas", "mujhe nayi car leni hai", "new car", "test drive ke liye kaun si gaadi hai", "मेरी गाड़ी खराब है", "what is the car price",
       "kya aapke paas gaadi ki service hoti hai", "gaadi kab tak milegi", "insurance ke liye kaun si car", "model"]


@pytest.mark.parametrize("q", ASKS)
def test_list(q):
    assert t.wants_lineup(q), q
    r = t.info_answer(q, False, t.find_models(q))
    assert r and r.kind == "lineup", q
    assert all(t.short_name(m["model_key"]) in r.line for m in t.data().models)      # from the dealer data, none left out
    assert r.line.rstrip().endswith(".") and "callback" not in r.line.lower() and "naam" not in r.line and "number" not in r.line


@pytest.mark.parametrize("q", NOT)
def test_not_list(q):
    assert not t.wants_lineup(q), q


def test_prompt():
    from llm import rt_voice
    src = open(rt_voice.__file__, encoding="utf-8").read()
    assert 'Still nothing -> "main team se confirm' not in src and "WHICH CARS ARE THERE" in src
