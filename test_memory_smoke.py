"""Smoke test — no API key, no Gradio needed.
Run from SHAPE_Agent16/:  python test_memory_smoke.py
"""
import sys, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from shape.store import (init_db, log_episode, get_active_episodes,
                         get_distilled_memory, run_consolidation)

def run():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db = f.name
    print(f"Temp DB: {db}")
    init_db(db)

    e1 = log_episode("sess-A", "learner-01", 1, "fact",    "Loops", "for loops repeat code", db_path=db)
    e2 = log_episode("sess-A", "learner-01", 2, "skill",   "Loops", "wrote a for loop correctly", db_path=db)
    e3 = log_episode("sess-A", "learner-01", 3, "correction", "Loops", "range() not xrange()", db_path=db)
    print(f"Episode IDs: {e1}, {e2}, {e3}")
    assert all(isinstance(x, int) and x > 0 for x in [e1, e2, e3])

    active = get_active_episodes("learner-01", db_path=db)
    print(f"Active (non-superseded): {len(active)}")
    # The correction supersedes ALL prior episodes for the same subject,
    # so only e3 (the correction itself) survives. This is correct behavior.
    assert len(active) == 1, f"Expected 1 (the correction), got {len(active)}"
    assert active[0]["episode_type"] == "correction"

    report = run_consolidation("learner-01", db_path=db)
    print("Consolidation:", report)
    assert report["distilled_count"] >= 1
    assert "Loops" in report["subjects"]

    distilled = get_distilled_memory("learner-01", db_path=db)
    print(f"Distilled entries: {len(distilled)}")
    assert len(distilled) >= 1
    print(f"  Subject: {distilled[0]['subject']!r}  Content: {distilled[0]['content']!r}")

    mem_ctx = "\n".join(f"[{m['subject']}]: {m['content']}" for m in distilled[:3])
    assert "Loops" in mem_ctx
    print(f"\nInjected context preview:\n{mem_ctx}")

    os.unlink(db)
    print("\n✓ All assertions passed.")

if __name__ == "__main__":
    run()
