"""Compare browser recommendation and dialogue outputs to the actual Python engine."""
import itertools
import json
import subprocess
from build_pages import ROOT, snapshot
from backend.recommender import recommend_schemes
from backend.chatbot import handle_chat

data = snapshot()
schemes = data["schemes"]
profiles = [{}] + [
    dict(interests=[interest], age=age, state=state, gender=gender, annual_income=income)
    for interest, age, state, gender, income in itertools.product(
        data["flow"][0][3], (0, 21, 65), ("Punjab", "Rajasthan"), ("Woman", "Man"), (0, 300000)
    )
]
profiles += [
    {"interests": ["Agriculture"], "occupation": "Farmer", "category": "SC"},
    {"interests": ["Education and scholarships"], "education": "Undergraduate", "employment_status": "Student"},
    {"age": 120, "annual_income": 1000000000, "state": "Delhi", "gender": "Non-binary"},
    {"interests": "healthcare;housing", "category": "OBC"},
]
dialogues = []
for answers in [
    ["", "hello", "Education and scholarships", "130", "21 years old", "Atlantis", "from Punjab",
     "Woman", "2,50,000", "Undergraduate", "Student", "skip", "Prefer not to say", "why", "more", "restart"],
    ["", "Agriculture"] + ["skip"] * 8,
    ["", "business", "skip", "skip", "skip", "skip", "skip", "Farmer", "farmer", "SC"],
]:
    stage, profile = "start", {}
    for message in answers:
        args = dict(stage=stage, message=message, profile=profile)
        expected = handle_chat(message, profile, stage, schemes)
        dialogues.append({"args": args, "expected": expected})
        stage, profile = expected["stage"], expected["profile"]
payload = {
    "snapshot": data,
    "profiles": [{"profile": p, "expected": recommend_schemes(schemes, p)} for p in profiles],
    "dialogues": dialogues,
}
subprocess.run(["node", str(ROOT / "static_fallback/test.js")], input=json.dumps(payload), text=True, check=True)
print(f"Static parity passed: {len(profiles)} profiles, {len(dialogues)} guided responses.")
