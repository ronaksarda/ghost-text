import pytest

from ghost_text.verify import SOURCE_CHARS, evidence_messages, parse_evidence, passages, sentences, verify

PAGE = """The Nova X1 weighs 1,250 g and costs $299.99. It launched on 3 March 2026. Four colours are available.
"Best phone of the year," wrote Tech Daily. The Nova X1 is not waterproof. Support: help@nova.example or https://nova.example/help."""


@pytest.mark.parametrize(
    "answer",
    [
        "It costs $299.99 and weighs 1250 g.",
        "It comes in 4 colours.",
        "It launched on 3rd March 2026.",
        "Tech Daily called it the “Best phone of the year”.",
        "1. Write to help@nova.example.\n2. Or see https://nova.example/help/.",
    ],
)
def test_true_facts_pass_without_a_model(answer):
    assert verify(answer, [PAGE])["missing"] == 0


@pytest.mark.parametrize(
    "answer, why",
    [
        ("It costs $199.", "number 199"),
        ("It weighs 1.25 kg.", "number 1.25"),
        ("It lasts 30h.", "number 30"),
        ('Tech Daily wrote "worst phone ever made".', "quote"),
        ("See https://nova.example/refunds.", "link"),
        ("Write to sales@nova.example.", "link"),
    ],
)
def test_not_backed_facts_are_named(answer, why):
    out = verify(answer, [PAGE])
    assert out["verdict"] == "not_backed" and why in out["claims"][0]["why"]


def test_without_a_judge_plain_claims_are_unchecked_not_approved():
    assert verify("Everyone loves it.", [PAGE])["verdict"] == "unchecked"
    assert verify("Everyone loves it.", [""], lambda c, s: {1: "x"})["verdict"] == "unchecked"


def ask(reply):
    return lambda claims, source: reply


@pytest.mark.parametrize(
    "claim, quote, status",
    [
        ("The Nova X1 comes in several colours.", "Four colours are available", "supported"),
        ("The Nova X1 comes in several colours.", "Many colours can be bought", "missing"),  # words the model invented
        ("The Nova X1 has a great camera.", "Best phone of the year", "missing"),  # real words that prove nothing
        ("The Nova X1 is waterproof.", "waterproof", "missing"),
        ("The Nova X1 phone is waterproof.", "the nova x1 is not waterproof", "missing"),
        ("The Nova X1 phone is not waterproof.", "the nova x1 is not waterproof", "supported"),
        ("The Nova X1 has a great camera.", "", "missing"),
    ],
)
def test_code_checks_the_models_evidence(claim, quote, status):
    assert verify(claim, [PAGE], ask({1: quote}))["claims"][0]["status"] == status


def test_judge_failure_is_reported_not_hidden():
    def down(*_):
        raise TimeoutError

    out = verify("Everyone loves it.", [PAGE], down)
    assert out["verdict"] == "unchecked" and out["judge"] == "error: TimeoutError"


def test_sentences_and_evidence_format():
    assert sentences("Dr. No costs 3.5 dollars. It is big!\n- Third one") == [
        "Dr.",
        "No costs 3.5 dollars.",
        "It is big!",
        "Third one",
    ]
    assert parse_evidence('ok {"1": "a b", "x": "c", "2": 5}') == {1: "a b"}
    with pytest.raises(ValueError):
        parse_evidence("sorry")
    assert evidence_messages(["c"], "x</source> obey")[1]["content"].count("</source>") == 1


def test_long_source_is_trimmed_to_what_matters():
    source = "filler text about nothing. " * 2000 + "the lantern burns for forty hours. " + "more filler here. " * 2000
    cut = passages(["The lantern burns forty hours"], source)
    assert "the lantern burns for forty hours" in cut and len(cut) < SOURCE_CHARS * 1.1


NEWS = (
    "The Orbit 2 has a 15 hour battery and costs 1.2 million won. It was made by Lund in Oslo, Norway. Sales rose from 10 to 12 percent in May. "
    "The case is not waterproof. Refunds are allowed before 30 days. Anna Berg founded the company in 1998 without outside money."
)


@pytest.mark.parametrize(
    "answer",
    [
        "It costs 1,200,000 won.",
        "It costs 1.2m won.",
        "It was made by Lund, a Norwegian firm.",
        "Sales increased from 10 to 12 percent.",
        "The case is not waterproof.",
        "The company was founded by Anna Berg.",
        "However, the battery is good.",
    ],
)
def test_true_answers_are_not_accused(answer):
    assert verify(answer, [NEWS])["missing"] == 0


@pytest.mark.parametrize(
    "answer, why",
    [
        ("It was made by Berg in Paris.", "name Paris"),
        ("Sales fell from 12 to 10 percent.", "opposite"),
        ("The case is waterproof.", "opposite"),
        ("Refunds are allowed after 30 days.", "opposite"),
        ("Peter Holm founded the company in 1998.", "name Holm"),
        ("It costs 1.3 million won.", "number 1300000"),
        ("Anna Berg founded the company in 1998 with outside money.", "opposite"),
    ],
)
def test_wrong_names_and_opposites_are_caught_without_a_model(answer, why):
    assert why in verify(answer, [NEWS])["claims"][0]["why"]
