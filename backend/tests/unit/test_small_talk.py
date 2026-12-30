"""Greetings and thanks need no language model, and questions are no small talk."""

import pytest

from app.services.small_talk import SUGGESTIONS, reply


@pytest.mark.parametrize(
    ("message", "said"),
    [
        ("hi", "Hi!"),
        ("Hello!!", "Hi!"),
        ("good morning sir", "Hi!"),
        ("hii bro how r u", "I'm fine"),
        ("thank you so much bro", "You're welcome!"),
        ("ok thanks bye", "You're welcome! Bye!"),
        ("what can u do", "You can ask about"),
        ("who are you?", "You can ask about"),
        ("this is wrong", "Sorry about that"),
        ("ok", "Okay."),
        ("??", "What would you like to know?"),
    ],
)
def test_small_talk(message, said):
    answered = reply(message)
    assert answered and said in answered[0]


@pytest.mark.parametrize(
    "message",
    [
        "hi when is my next class",
        "help me with os",
        "who is the hod",
        "what do you know about paging",
        "no class today?",
        "",
    ],
)
def test_questions_are_no_small_talk(message):
    assert reply(message) is None


def test_an_answer_to_a_question_is_no_small_talk():
    assert reply("yes", "Do you mean CSE B?") is None
    assert reply("thanks", "Do you mean CSE B?") == ("You're welcome!", [])
    assert reply("fine?", "You can borrow 5 books at a time.") is None  # The money for a late book.
    assert reply("hi") == ("Hi! What would you like to know?", SUGGESTIONS)
