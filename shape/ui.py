"""SHAPE — Gradio interface (learner-first layout).

Learner tabs:  1. Learn   2. My Progress   3. Assessment
Dev/Instructor panel: collapsed Accordion at the bottom with
  Agent Workspace, Adaptive Policy, Team Workspace, Export Center.

Branding: SHAPE (base) powered by Agent 16 extension.
"""
import csv
import io
import json
import os
import random
import uuid

import gradio as gr
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from .agents import (agent_reply, generate_report_draft, handle_device_message,
                     llm_mode, orchestrate, team_evidence_summary)
from .policy import (STRATEGIES, new_q_table, q_table_rows, reward_for,
                     select_strategy, update_q)
from .store import (ASSESSMENT, CATEGORIES, CONTRIBUTION_FIELDS, LESSONS,
                    MEMBER_NAMES, PATHWAY, RESOURCES, get_attempts,
                    get_contributions, get_lesson, init_db, load_policy,
                    progress_summary, record_attempt, save_contribution,
                    save_policy)
from .tools import retrieve_lesson_tool, run_code_tool

DB = "shape.db"


def _lesson_choices():
    return [(f"{l['id']} — {l['title']}", l["id"]) for l in LESSONS]


def _progress_figure(learner_id):
    attempts = get_attempts(DB, learner_id)
    fig, ax = plt.subplots(figsize=(6, 3))
    if not attempts:
        ax.text(0.5, 0.5, "No attempts yet — submit code in the Learn tab.",
                ha="center", va="center")
        ax.set_title("Your progress")
    else:
        xs = list(range(1, len(attempts) + 1))
        ax.plot(xs, [a["passed"] for a in attempts], marker="o", label="Correct (1=yes)")
        ax.plot(xs, [a["hints_used"] for a in attempts], marker="s", label="Hints used")
        ax.set_xlabel("Attempt")
        ax.set_ylabel("Count")
        ax.set_title(f"Progress — {learner_id} ({len(attempts)} attempts)")
        ax.set_ylim(-0.2, max(2, max(a["hints_used"] for a in attempts) + 1))
        ax.legend(fontsize=8)
        ax.grid(True, alpha=0.3)
    fig.tight_layout()
    return fig


def _synthetic_figure():
    """SYNTHETIC DEMO ONLY — never real student results."""
    fig, ax = plt.subplots(figsize=(6, 3))
    groups = ["Fixed instruction", "Adaptive SHAPE"]
    pre = [52, 53]
    post = [61, 74]
    x = range(len(groups))
    ax.bar([i - 0.2 for i in x], pre, 0.4, label="Pre-test (synthetic)")
    ax.bar([i + 0.2 for i in x], post, 0.4, label="Post-test (synthetic)")
    ax.set_xticks(list(x))
    ax.set_xticklabels(groups)
    ax.set_ylabel("Mean score (%)")
    ax.set_title("SYNTHETIC DEMO ONLY — fixed vs adaptive (made-up data)")
    ax.set_ylim(0, 100)
    ax.legend(fontsize=8)
    fig.tight_layout()
    return fig


def _attempts_df(learner_id):
    rows = get_attempts(DB, learner_id)
    if not rows:
        return pd.DataFrame(columns=["lesson", "passed", "hints", "reward", "strategy"])
    return pd.DataFrame([{"lesson": r["lesson_id"], "passed": r["passed"],
                          "hints": r["hints_used"], "reward": r["reward"],
                          "strategy": r["strategy"]} for r in rows])


def _contrib_df():
    rows = get_contributions(DB)
    if not rows:
        return pd.DataFrame(columns=CONTRIBUTION_FIELDS)
    return pd.DataFrame([{k: r.get(k, "") for k in CONTRIBUTION_FIELDS} for r in rows])


def build_demo():
    init_db(DB)
    q_table = load_policy(DB, new_q_table())
    policy_before = dict(q_table)
    mode_text, _ = llm_mode()

    with gr.Blocks(title="SHAPE") as demo:

        # ── Header ────────────────────────────────────────────────────────────
        gr.Markdown("# SHAPE — Student-centered Handheld Architecture for Programming Education")
        gr.Markdown(
            f"**Engine:** SHAPE Core · **Extension:** Agent 16 · "
            f"**Course:** ITAI2376, Houston Community College\n\n"
            f"**Mode:** {mode_text}  \n"
            "_No API key? The app uses local fallback templates and always says so._"
        )

        # ── Shared state ──────────────────────────────────────────────────────
        hint_state    = gr.State(0)
        pre_state     = gr.State(None)
        session_state = gr.State("")
        turn_state    = gr.State(0)

        # ══════════════════════════════════════════════════════════════════════
        # LEARNER TABS
        # ══════════════════════════════════════════════════════════════════════
        with gr.Tabs():

            # ── 1. Learn ──────────────────────────────────────────────────────
            with gr.Tab("1. Learn"):
                with gr.Row():
                    learner_id = gr.Textbox(
                        label="Your learner ID (use a code, not your real name — e.g. learner-01)",
                        value="learner-01", scale=2)
                    lesson_dd = gr.Dropdown(
                        choices=_lesson_choices(), value="L1",
                        label="Lesson", scale=1)

                gr.Markdown("---")

                with gr.Row():
                    with gr.Column(scale=1):
                        gr.Markdown("### Concept")
                        concept_box = gr.Textbox(label="", lines=5, show_label=False)
                        gr.Markdown("### Worked example")
                        example_box = gr.Code(label="", language="python", lines=5)
                        gr.Markdown("### Exercise")
                        exercise_box = gr.Textbox(label="", lines=3, show_label=False)

                    with gr.Column(scale=1):
                        gr.Markdown("### Your code")
                        code_box = gr.Code(label="", language="python", lines=8)
                        with gr.Row():
                            submit_btn = gr.Button("▶ Submit code", variant="primary")
                            hint_btn   = gr.Button("💡 Get a hint")
                        feedback_box = gr.Textbox(label="Feedback", lines=4)
                        hint_box     = gr.Textbox(label="Hint", lines=2)

                gr.Markdown("---")
                gr.Markdown("### Concept check")
                check_q = gr.Textbox(label="Question", lines=2, interactive=False)
                check_a = gr.Textbox(label="Your answer")
                check_btn = gr.Button("Check answer")
                check_out = gr.Textbox(label="Result", lines=2)

                # ── callbacks ─────────────────────────────────────────────────
                def on_lesson(lid):
                    lesson = get_lesson(lid)
                    return (lesson["concept"], lesson["example"], lesson["exercise"],
                            lesson["concept_check_q"], "", "", 0)

                lesson_dd.change(on_lesson, inputs=[lesson_dd],
                                 outputs=[concept_box, example_box, exercise_box,
                                          check_q, feedback_box, hint_box, hint_state])

                def on_submit(learner, lid, code, hints, sess, turn):
                    if not sess:
                        sess = uuid.uuid4().hex
                    turn = int(turn or 0) + 1
                    result = orchestrate(
                        learner, "check my code", lesson_id=lid,
                        code=code, hints_used=int(hints or 0), q_table=q_table,
                        session_id=sess, turn_number=turn, db_path=DB)
                    tr = result.get("tool_result")
                    reward = reward_for(tr["passed"], int(hints or 0)) if tr else 0.0
                    record_attempt(DB, learner, lid, code,
                                   tr["passed"] if tr else False,
                                   int(hints or 0), reward, result["agent"])
                    save_policy(DB, q_table)
                    passed = tr["passed"] if tr else False
                    text = (
                        f"{'✓ Correct!' if passed else '✗ Not yet correct.'}\n"
                        f"Output:   {tr['stdout'].strip()!r}\n"
                        f"Expected: {tr['expected']!r}\n"
                        f"Reward: {reward:+.0f} · Agent: {result['agent']}\n\n"
                        f"{result['response']}"
                    )
                    return text, 0, sess, turn

                submit_btn.click(
                    on_submit,
                    inputs=[learner_id, lesson_dd, code_box, hint_state,
                            session_state, turn_state],
                    outputs=[feedback_box, hint_state, session_state, turn_state])

                def on_hint(lid, hints):
                    lesson = get_lesson(lid)
                    n = int(hints or 0)
                    if n >= len(lesson["hints"]):
                        return "No more hints — try the worked example again.", n
                    return f"Hint {n+1}/{len(lesson['hints'])}: {lesson['hints'][n]}", n + 1

                hint_btn.click(on_hint, inputs=[lesson_dd, hint_state],
                               outputs=[hint_box, hint_state])

                def on_check(lid, answer):
                    lesson = get_lesson(lid)
                    ok = (lesson["concept_check_a"].lower() in (answer or "").lower()
                          or (answer or "").lower() in lesson["concept_check_a"].lower())
                    if ok:
                        return "✓ Correct."
                    return f"Not quite. Expected idea: {lesson['concept_check_a']}"

                check_btn.click(on_check, inputs=[lesson_dd, check_a], outputs=[check_out])

            # ── 2. My Progress ────────────────────────────────────────────────
            with gr.Tab("2. My Progress"):
                prog_learner = gr.Textbox(label="Learner ID", value="learner-01")
                refresh_btn  = gr.Button("Refresh", variant="primary")
                prog_summary = gr.Markdown()
                prog_plot    = gr.Plot(label="Attempts over time")
                prog_df      = gr.Dataframe(label="All attempts", interactive=False)

                def on_refresh(learner):
                    s = progress_summary(DB, learner)
                    md = (
                        f"**Attempts:** {s['attempts']} · "
                        f"**Correct:** {s['correct']} · "
                        f"**Accuracy:** {s['accuracy']}% · "
                        f"**Hints used:** {s['hints']} · "
                        f"**Lessons completed:** {s['lessons_done']} / {len(LESSONS)} · "
                        f"**Total reward:** {s['total_reward']}"
                    )
                    return md, _progress_figure(learner), _attempts_df(learner)

                refresh_btn.click(on_refresh, inputs=[prog_learner],
                                  outputs=[prog_summary, prog_plot, prog_df])

            # ── 3. Assessment ─────────────────────────────────────────────────
            with gr.Tab("3. Assessment"):
                gr.Markdown(
                    "### Pre / post assessment\n"
                    "Take the pre-test before you start, then the post-test after finishing "
                    "all lessons. The same 5 questions are used both times so the change is "
                    "measurable. A score change is **not** proof of learning on its own.")
                assess_inputs = []
                for i, item in enumerate(ASSESSMENT):
                    assess_inputs.append(
                        gr.Radio(choices=item["options"],
                                 label=f"Q{i+1}. {item['q']}"))
                with gr.Row():
                    pre_btn  = gr.Button("Score pre-test")
                    post_btn = gr.Button("Score post-test")
                assess_out = gr.Textbox(label="Result", lines=3)

                def on_pre(*answers):
                    score = sum(1 for a, item in zip(answers, ASSESSMENT)
                                if a == item["answer"])
                    return (f"Pre-test: {score}/5 correct. "
                            "Take the post-test after finishing the lessons."), score

                def on_post(*args):
                    *answers, pre = args
                    score = sum(1 for a, item in zip(answers, ASSESSMENT)
                                if a == item["answer"])
                    if pre is None:
                        return (f"Post-test: {score}/5 correct. "
                                "No pre-test score recorded in this session."), None
                    change = score - int(pre)
                    return (f"Post-test: {score}/5 · Pre-test: {pre}/5 · "
                            f"Change: {change:+d}"), pre

                pre_btn.click(on_pre, inputs=assess_inputs,
                              outputs=[assess_out, pre_state])
                post_btn.click(on_post, inputs=assess_inputs + [pre_state],
                               outputs=[assess_out, pre_state])

        # ══════════════════════════════════════════════════════════════════════
        # DEV / INSTRUCTOR PANEL  (collapsed by default)
        # ══════════════════════════════════════════════════════════════════════
        with gr.Accordion("⚙ Instructor / Developer Panel", open=False):
            gr.Markdown(
                "_This panel is for instructors, developers, and graders. "
                "Learners do not need to open it._")

            with gr.Tabs():

                # ── Agent Workspace ───────────────────────────────────────────
                with gr.Tab("Agent Workspace"):
                    gr.Markdown(
                        "Send any message through the full 8-step orchestrator and "
                        "inspect every decision. Useful for debugging and grading.")
                    ws_learner  = gr.Textbox(label="Learner ID", value="learner-01")
                    ws_lesson   = gr.Dropdown(choices=_lesson_choices(), value="L1",
                                              label="Lesson context")
                    ws_msg      = gr.Textbox(
                        label="Message (try: 'explain loops', 'debug my code', "
                              "'what should I do next?')", lines=3)
                    ws_code     = gr.Code(
                        label="Optional code (leave blank for a plain question)",
                        language="python", lines=4)
                    ask_btn     = gr.Button("Run orchestrator", variant="primary")
                    with gr.Row():
                        ws_agent    = gr.Textbox(label="Agent role")
                        ws_mode     = gr.Textbox(label="LLM or fallback?")
                    ws_decision = gr.Textbox(label="Instructional decision", lines=2)
                    ws_tools    = gr.Textbox(label="Tool activity", lines=2)
                    ws_log      = gr.Textbox(label="8-step reasoning log", lines=10)
                    ws_resp     = gr.Textbox(label="Response", lines=5)

                    def on_ask(learner, lid, message, code):
                        code_arg = code if code and code.strip() else None
                        out = orchestrate(learner, message, lesson_id=lid,
                                          code=code_arg, q_table=q_table)
                        tools = ("\n".join(f"{t['tool']}: {t['input']}"
                                           for t in out["tool_calls"])
                                 or "No tool used.")
                        return (out["agent"], out["mode"], out["decision"],
                                tools, "\n".join(out["log"]), out["response"])

                    ask_btn.click(on_ask,
                                  inputs=[ws_learner, ws_lesson, ws_msg, ws_code],
                                  outputs=[ws_agent, ws_mode, ws_decision,
                                           ws_tools, ws_log, ws_resp])

                # ── Adaptive Policy ───────────────────────────────────────────
                with gr.Tab("Adaptive Policy"):
                    gr.Markdown(
                        "A reward increase is **not** proof of learning. "
                        "Learning is measured independently with the Assessment tab.")
                    adapt_refresh   = gr.Button("Refresh policy")
                    adapt_table     = gr.Dataframe(
                        label="Q-table (strategy → Q-value before / now)",
                        headers=["Strategy", "Q before", "Q now"],
                        interactive=False)
                    adapt_strategy  = gr.Textbox(
                        label="Next strategy the policy would select, and why",
                        lines=3)
                    adapt_plot      = gr.Plot(label="Synthetic evaluation (demo data only)")

                    def on_adapt():
                        rows = [[s,
                                 round(float(policy_before.get(s, 0.0)), 3),
                                 round(float(q_table.get(s, 0.0)), 3)]
                                for s in STRATEGIES]
                        choice, reason = select_strategy(q_table, rng=random.Random(0))
                        return (pd.DataFrame(rows, columns=["Strategy", "Q before", "Q now"]),
                                f"Selected: {choice}. {reason}",
                                _synthetic_figure())

                    adapt_refresh.click(on_adapt, inputs=[],
                                        outputs=[adapt_table, adapt_strategy, adapt_plot])

                # ── Team Workspace ────────────────────────────────────────────
                with gr.Tab("Team Workspace"):
                    gr.Markdown(
                        "Record Design, Coding, Testing, and Reflection contributions. "
                        "Full names for Cherluk, Olu, and Taki are editable — not invented here.")
                    with gr.Row():
                        tw_member = gr.Dropdown(choices=MEMBER_NAMES,
                                                label="Member")
                        tw_full   = gr.Textbox(label="Full name (editable)")
                        tw_date   = gr.Textbox(label="Date (YYYY-MM-DD)",
                                               value="2026-11-22")
                    with gr.Row():
                        tw_stream = gr.Textbox(label="Workstream", value="SHAPE")
                        tw_cat    = gr.Dropdown(choices=CATEGORIES, label="Category")
                    tw_task     = gr.Textbox(label="Task completed")
                    tw_contrib  = gr.Textbox(label="Specific contribution", lines=3)
                    with gr.Row():
                        tw_evidence   = gr.Textbox(label="Evidence description", lines=2)
                        tw_link       = gr.Textbox(label="Evidence link / filename")
                    tw_decisions  = gr.Textbox(label="Technical decisions", lines=2)
                    tw_challenges = gr.Textbox(label="Challenges", lines=2)
                    tw_outcome    = gr.Textbox(label="Outcome", lines=2)
                    tw_reflection = gr.Textbox(label="Reflection", lines=3)
                    with gr.Row():
                        tw_save    = gr.Button("Save contribution", variant="primary")
                        tw_refresh = gr.Button("Refresh list")
                    tw_status = gr.Textbox(label="Status", lines=1)
                    tw_df     = gr.Dataframe(label="Contribution log", interactive=False)
                    tw_file   = gr.File(label="Import CSV")
                    tw_import = gr.Button("Import CSV")

                    def on_save(member, full, date_, stream, cat, task, contrib,
                                ev, link, decisions, challenges, outcome, reflection):
                        if not member or not task.strip():
                            return "Member and task are required.", _contrib_df()
                        rec = {"member": member, "full_name": full, "date": date_,
                               "workstream": stream, "category": cat, "task": task,
                               "contribution": contrib, "evidence": ev,
                               "evidence_link": link, "decisions": decisions,
                               "challenges": challenges, "outcome": outcome,
                               "reflection": reflection}
                        save_contribution(DB, rec)
                        return f"Saved: {member} — {task}", _contrib_df()

                    tw_save.click(on_save,
                                  inputs=[tw_member, tw_full, tw_date, tw_stream,
                                          tw_cat, tw_task, tw_contrib, tw_evidence,
                                          tw_link, tw_decisions, tw_challenges,
                                          tw_outcome, tw_reflection],
                                  outputs=[tw_status, tw_df])
                    tw_refresh.click(lambda: _contrib_df(), inputs=[], outputs=[tw_df])

                    def on_import(file):
                        if file is None:
                            return "Choose a CSV file first.", _contrib_df()
                        path = file.name if hasattr(file, "name") else str(file)
                        n = 0
                        with open(path, newline="", encoding="utf-8") as fh:
                            for row in csv.DictReader(fh):
                                rec = {k: (row.get(k, "") or "")
                                       for k in CONTRIBUTION_FIELDS}
                                if rec.get("member") and rec.get("task"):
                                    save_contribution(DB, rec)
                                    n += 1
                        return f"Imported {n} record(s).", _contrib_df()

                    tw_import.click(on_import, inputs=[tw_file],
                                    outputs=[tw_status, tw_df])

                # ── Export Center ─────────────────────────────────────────────
                with gr.Tab("Export Center"):
                    gr.Markdown(
                        "All exports are generated from the actual records in `shape.db`. "
                        "Report drafts flag missing evidence — they never invent work.")
                    with gr.Row():
                        exp_contrib = gr.Button("Export contributions CSV")
                        exp_eval    = gr.Button("Export evaluation CSV")
                        exp_prog    = gr.Button("Export progress CSV")
                    exp_file = gr.File(label="Download")
                    gen_btn  = gr.Button("Generate report drafts + team summary",
                                         variant="primary")
                    gen_out  = gr.Textbox(label="Generated drafts", lines=20)
                    gr.Markdown("#### Hardware mock")
                    hw_msg = gr.Textbox(
                        label="Test device message (JSON)",
                        value='{"device_id":"pi-zero-01","event":"lesson_start",'
                              '"lesson_id":"L1","action":"next",'
                              '"timestamp":"2026-11-22T09:00:00"}',
                        lines=2)
                    hw_btn = gr.Button("Send test message")
                    hw_out = gr.Textbox(label="Result", lines=2)

                    def export_csv(kind):
                        if kind == "contributions":
                            rows  = get_contributions(DB)
                            path  = "SHAPE_contributions.csv"
                            fields = CONTRIBUTION_FIELDS
                        else:
                            rows  = get_attempts(DB)
                            path  = ("SHAPE_evaluation.csv" if kind == "evaluation"
                                     else "SHAPE_progress.csv")
                            fields = ["learner_id", "lesson_id", "passed",
                                      "hints_used", "reward", "strategy"]
                        with open(path, "w", newline="", encoding="utf-8") as fh:
                            w = csv.DictWriter(fh, fieldnames=fields)
                            w.writeheader()
                            for r in rows:
                                w.writerow({k: r.get(k, "") for k in fields})
                        return path

                    exp_contrib.click(lambda: export_csv("contributions"),
                                      inputs=[], outputs=[exp_file])
                    exp_eval.click(lambda: export_csv("evaluation"),
                                   inputs=[], outputs=[exp_file])
                    exp_prog.click(lambda: export_csv("progress"),
                                   inputs=[], outputs=[exp_file])

                    def on_generate():
                        rows  = get_contributions(DB)
                        parts = []
                        for member in MEMBER_NAMES:
                            draft = generate_report_draft(member, rows)
                            fname = f"SHAPE_Report_Draft_{member.replace(' ', '_')}.md"
                            with open(fname, "w", encoding="utf-8") as fh:
                                fh.write(draft)
                            parts.append(draft)
                        summary = team_evidence_summary(rows)
                        with open("SHAPE_Team_Evidence_Summary.md", "w",
                                  encoding="utf-8") as fh:
                            fh.write(summary)
                        parts.append(summary)
                        return "\n\n---\n\n".join(parts)

                    gen_btn.click(on_generate, inputs=[], outputs=[gen_out])

                    def on_hw(msg):
                        try:
                            data = json.loads(msg)
                        except Exception as e:
                            return f"Invalid JSON: {e}"
                        return str(handle_device_message(data))

                    hw_btn.click(on_hw, inputs=[hw_msg], outputs=[hw_out])

        # ── Pre-fill Lesson 1 on load ──────────────────────────────────────────
        demo.load(
            lambda: (LESSONS[0]["concept"], LESSONS[0]["example"],
                     LESSONS[0]["exercise"], LESSONS[0]["concept_check_q"]),
            inputs=[],
            outputs=[concept_box, example_box, exercise_box, check_q])

    return demo
