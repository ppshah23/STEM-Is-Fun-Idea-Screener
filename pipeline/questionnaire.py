"""The teacher intake questionnaire: five questions up front, the rest in the chat.

This runs BEFORE the Idea Screener, and it is deliberately short. Only the
questions that (a) the screener cannot start without, or (b) carry real weight
in the feasibility rubric AND cannot be inferred from the idea text, are asked
as a form. Everything else is handed to the interview as FOLLOW_UP_TOPICS, so
the chat works through it conversationally with tappable options instead of
making a teacher fill in thirty boxes before they see anything happen.

Why these five:
  idea_text          the screener has nothing to screen without it
  grade_band         anchors the safety check, which is a hard gate, and costs
                     one tap to answer
  total_time         time_scope_fit (weight 18); scope is unguessable
  materials_on_hand  materials_feasibility (weight 20, second-highest); nobody
                     can guess what's in a given supply closet
  teach_or_learn     instructor_capability (weight 18); teachers never
                     volunteer "I've never done this," so it has to be asked
                     in a way that makes either answer respectable

Single source of truth: the web app fetches the bank from /api/questionnaire
rather than keeping its own copy, so the form can't drift from the context the
pipeline reads.
"""

from __future__ import annotations

SECTIONS = [
    {"key": "basics", "name": "The basics"},
]

# type: "text" free response | "one" pick one | "many" pick any number.
# Chip questions also accept typed detail, so nobody is boxed in by the options.
QUESTIONS = [
    {
        "id": "idea_text",
        "section": "basics",
        "type": "text",
        "question": "What's your idea?",
        "help": "A sentence or two is plenty. Rough is fine -- we'll fill in the details by talking.",
        "placeholder": "e.g. I want my students to build something that waters a plant by itself.",
    },
    {
        "id": "grade_band",
        "section": "basics",
        "type": "one",
        "question": "What grade or age are your students?",
        "options": ["K-2", "3-5", "6-8", "9-12", "Mixed ages"],
    },
    {
        "id": "total_time",
        "section": "basics",
        "type": "one",
        "question": "How much total time do you have with them?",
        "help": "A rough shape is fine. We can pin down exact session lengths later.",
        "options": [
            "A single class period",
            "A few class periods",
            "About a week",
            "Several weeks",
            "Not sure yet",
        ],
    },
    {
        "id": "materials_on_hand",
        "section": "basics",
        "type": "many",
        "question": "What do you already have on hand?",
        "help": "Pick anything you're fairly sure is in a closet somewhere. 'Nothing yet' is completely fine.",
        "options": [
            "Arduino or robotics kits",
            "Basic electronics (wires, LEDs, batteries)",
            "Craft supplies",
            "Tablets or laptops",
            "A 3D printer",
            "Nothing yet",
        ],
    },
    {
        "id": "teach_or_learn",
        "section": "basics",
        "type": "one",
        "question": "Would you rather teach something you already know well, or learn this alongside your students?",
        "help": "Both are good answers. Learning alongside students is a normal way to run a project like this.",
        "options": ["I know this area well", "I'd be learning alongside them", "Somewhere in between"],
    },
]

QUESTIONS_BY_ID = {q["id"]: q for q in QUESTIONS}

# Everything the form no longer asks. The interview receives this as its
# agenda (see skills/curriculum-interview.md) and works through whatever
# actually matters for the idea in front of it -- in its own order, skipping
# anything the conversation has already settled. Grouped so the interview can
# tell a materials question from a classroom-logistics one.
FOLLOW_UP_TOPICS = {
    "Students and grouping": [
        "How many students?",
        "Do they work on their own, in pairs, or in groups?",
        "What's the range in the room -- are some kids way ahead of others?",
        "If a few students finish early, what would you want them doing?",
        "What are your students into right now?",
    ],
    "Time and rhythm": [
        "How long is each individual session?",
        "Are sessions back-to-back days, or spread out?",
        "Is that a hard ceiling, or could it stretch?",
        "Is there a date this needs to be ready by?",
    ],
    "Materials, money, space": [
        "Is there money for materials, and does someone have to approve it?",
        "Can a half-finished build stay out between sessions, or does everything get packed away?",
        "Where does this happen -- classroom with desks, a lab with sinks and outlets, a library?",
        "Can you install software on the school computers, or are they locked down?",
        "Is there wifi in the room?",
    ],
    "Goals and fit": [
        "What should students walk away with -- something they built, a skill, or an understanding?",
        "Is this connected to something you already teach, or standalone enrichment?",
        "Does this need to be graded, or shown to parents or at a showcase?",
        "Picture the last ten minutes of the last session. What are students doing or holding?",
    ],
    "Your experience and support": [
        "Have you taught anything hands-on like this before? What happened?",
        "Who else is in the room -- a TA, a parent volunteer, or just you?",
        "If a student's project didn't work and you had to debug it on the spot, how would that feel?",
    ],
    "Depth and limits": [
        "Would you rather go deep on one part, or cover more ground more lightly?",
        "If you ran out of time, what's the one part you would not want to cut?",
        "Anything you specifically don't want to spend time on?",
    ],
    "The big one": [
        "What's your biggest worry about trying this?",
        "What would make you feel confident walking into the first session?",
    ],
}

# Answers the teacher gave as a non-answer. Treated as unanswered for context,
# so the interview knows it's still an open thread rather than a settled fact.
NON_ANSWERS = {"not sure", "not sure yet", "no idea", "unsure", "dunno", "idk"}


def bank() -> dict:
    """The question bank, as served to any frontend."""
    return {"sections": SECTIONS, "questions": QUESTIONS}


def follow_up_topics() -> dict:
    """The questions the form doesn't ask, for the interview to work through."""
    return FOLLOW_UP_TOPICS


def _section_name(key: str) -> str:
    for section in SECTIONS:
        if section["key"] == key:
            return section["name"]
    return key


def _answer_text(raw) -> str:
    """Normalize one answer. Chips arrive as a list, free text as a string."""
    if isinstance(raw, list):
        return ", ".join(str(item).strip() for item in raw if str(item).strip())
    if raw is None:
        return ""
    return str(raw).strip()


def answered_ids(answers: dict | None) -> list[str]:
    """Ids with a real answer, in bank order -- skips and non-answers excluded."""
    if not answers:
        return []
    found = []
    for question in QUESTIONS:
        text = _answer_text(answers.get(question["id"]))
        if text and text.lower() not in NON_ANSWERS:
            found.append(question["id"])
    return found


def idea_text(answers: dict | None) -> str:
    """The teacher's own statement of the idea -- the first question's answer."""
    if not answers:
        return ""
    return _answer_text(answers.get("idea_text"))


def format_answers(answers: dict | None) -> str | None:
    """Render answers as a readable block for a skill's context.

    Returns None when nothing was answered, so callers can pass it straight
    through and have the model see no intake section at all rather than an
    empty heading it might read as 'the teacher declined to say'.
    """
    ids = set(answered_ids(answers))
    if not ids:
        return None

    lines: list[str] = []
    for question in QUESTIONS:
        if question["id"] in ids:
            lines.append(f"- {question['question']} {_answer_text(answers[question['id']])}")

    skipped = [q["question"] for q in QUESTIONS if q["id"] not in ids]
    if skipped:
        lines.append("")
        lines.append("Skipped or unsure (still open):")
        lines.extend(f"- {q}" for q in skipped)

    return "\n".join(lines).strip()
