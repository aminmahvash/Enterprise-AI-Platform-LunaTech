import sys
from app.services.question_router import get_question_router, QuestionRoute

router = get_question_router()

# Test opportunity routing
tests = [
    "فرصت‌های نیرو فراب",
    "نیرو فراب چند فرصت دارد؟",
    "فرصت‌های باز نیرو فراب",
    "فرصت‌های برنده نیرو فراب",
    "لیست فرصت‌های نیرو فراب",
]

with open("routing_output.txt", "w", encoding="utf-8") as f:
    for t in tests:
        result = router.classify(t)
        f.write(f"{t!r} -> {result.route} ({result.reason})\n")
        if result.params:
            f.write(f"  params: {result.params}\n")

    # Test anti-collision with tickets
    f.write("\n--- Anti-collision tests ---\n")
    collision_tests = [
        "نیرو فراب چند تیکت دارد؟",
        "تیکت‌های نیرو فراب",
    ]
    for t in collision_tests:
        result = router.classify(t)
        f.write(f"{t!r} -> {result.route} ({result.reason})\n")