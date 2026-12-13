"""A public activity insight must never receive private KB notes or their history."""

from vibesynergy.coach_runner import prompts
from vibesynergy.coach_runner.tools import INSIGHT_SCOPES, INSIGHT_TOOLS, ToolBox
from vibesynergy.query import coach_prompts, kb_notes, knowledge


def test_publication_prompt_and_kb_reads_exclude_note_text(runtime):
    slug = coach_prompts.slug_for("insight")
    knowledge.upsert_article(
        runtime.engine,
        slug=slug,
        title="Example prompt",
        topic="coach-prompts",
        body_md="Describe the session.",
        author="user",
    )
    marker = "Synthetic violet sundial"
    note = kb_notes.add_note(runtime.engine, slug, marker + " first", author="user")
    kb_notes.edit_note(runtime.engine, note["id"], marker + " second", author="user")
    prompt = prompts.job_prompt(runtime.settings, "insight", runtime.engine)
    assert "Describe the session." in prompt and marker not in prompt
    box = ToolBox(runtime, INSIGHT_SCOPES, only=INSIGHT_TOOLS, run={"task": "insight"})
    result, error = box.call("vibesynergy_kb_get", {"slug": slug})
    assert not error and "Describe the session." in result and marker not in result
