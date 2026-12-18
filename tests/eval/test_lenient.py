import pytest
from eval.phase1.lenient import false_accept_rate, lenient, light, verbal_no


def test_gender_and_number_do_not_matter() -> None:
    assert lenient("El morro y las pezuñas son oscuros [1].", ["oscuras."])
    assert lenient("Ohzora lanzó antologías del manga.", ["una antología"])


def test_short_answer_inside_a_long_gold_counts() -> None:
    gold = ["Comenzó su carrera en la película de terror A Nightmare on Elm Street"]
    assert lenient("A Nightmare on Elm Street", gold)


def test_single_word_inside_a_long_gold_does_not_count() -> None:
    assert not lenient("película", ["Comenzó su carrera en la película de terror"])


def test_wrong_answers_stay_wrong() -> None:
    assert not lenient("Shiraz cuenta con 71 líneas de autobuses.", ["500.000"])
    assert not lenient("", ["1998"])


def test_numbers_keep_word_boundaries() -> None:
    assert not lenient("En 2010 se vendió.", ["10"])
    assert lenient("Se vendió en 1998.", ["1998"])


def test_short_words_keep_their_ending() -> None:
    assert light("sol y casa más") == "sol y cas mas"
    assert light("los gas") == "gas"  # «los» es artículo; «gas» tiene 3 letras


def test_verbal_no() -> None:
    assert verbal_no("No se especifica en los fragmentos qué país.")
    assert verbal_no("The fragments do not mention it.")
    assert not verbal_no("Los vikingos viajaban en barcos.")


def test_false_accept_rate_pairs_each_answer_with_another_question() -> None:
    answers = ["Se vendió en 1998.", "Es azul.", "Lo dirige Ana."]
    golds = [["1998"], ["azul"], ["Ana"]]
    assert false_accept_rate(answers, golds) == 0.0
    assert false_accept_rate(answers, [["azul"], ["azul"], ["azul"]]) == pytest.approx(1 / 3)


def test_false_accept_rate_needs_two_answers() -> None:
    with pytest.raises(ValueError):
        false_accept_rate(["a"], [["a"]])
