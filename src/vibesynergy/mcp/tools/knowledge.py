"""MCP tools: knowledge (split from mcp/server.py)."""

from __future__ import annotations

import contextlib
from datetime import date as date_type
from typing import Any, Literal

from mcp.server.mcpserver.exceptions import ToolError

from vibesynergy.coach_runner import contract
from vibesynergy.mcp.identity import current_author
from vibesynergy.mcp.server import (
    READ,
    WRITE,
    ToolKit,
)
from vibesynergy.query import (
    coach_prompts,
    kb_language,
    knowledge,
    plan_gate,
)
from vibesynergy.query import (
    kb_notes as knowledge_notes,
)


def register(kit: ToolKit) -> None:
    engine = kit.engine
    tool = kit.tool
    envelope = kit.envelope
    notes_label = knowledge_notes.LABEL

    # Knowledge ---------------------------------------------------------------------------

    @tool(READ, "read")
    def vibesynergy_kb_search(query: str, topic: str | None = None) -> dict[str, Any]:
        """Search articles, rules and sources. ``topic`` keeps hits from that subject only.
        An article is also found by its slug, the one it has now or one it had before."""
        return envelope({"hits": knowledge.search(engine, query, topic=topic)})

    @tool(READ, "read")
    def vibesynergy_kb_get(
        slug: str | None = None,
        rule_id: str | None = None,
        language: str | None = None,
        versions: bool = False,
    ) -> dict[str, Any]:
        """One article by slug as it is now, or one rule by id (for example HRV-2) with its
        older versions. A slug an article had before still works (the answer carries the slug
        it has now). Without either: the list of articles in use. An article's history names
        its versions without their text; ``versions=true`` adds the full text of every older
        version and the changed lines (long: only to compare versions). Each version carries
        proposal: the knowledge-base proposal it came from (id, decided_by, decided_at), or
        null for a direct write. To read many rules' text at once use vibesynergy_kb_rules.

        An archived article is still read by its slug, with its history, for an audit or to
        bring it back; ``in_use`` is then false and nothing else (search, the handbook, the
        list, any context) carries it. Do not follow or cite it. A rule says ``in_use``
        the same way.

        ``body_md`` and ``title`` come in the athlete's language (Settings → System), or in
        ``language`` (nl or en) when given. ``language`` in the answer is the one returned,
        ``languages`` the ones the article has, and ``fallback`` is true when the wanted one
        is missing and the Dutch source text is returned instead. Rules and sources keep
        their own wording."""
        try:
            if rule_id:
                return envelope(knowledge.get_rule(engine, rule_id))
            if slug:
                job = (contract.current_run() or {}).get("task")
                article = knowledge.get_article(
                    engine,
                    slug,
                    include_notes=not coach_prompts.for_publication(job),
                    language=language
                    if language in kb_language.LANGUAGES
                    else kb_language.athlete_language(kit.settings),
                )
                return envelope(article if versions else knowledge.current_only(article))
        except LookupError as exc:
            raise ToolError(str(exc)) from exc
        return envelope({"articles": knowledge.active_articles(engine)})

    @tool(READ, "read")
    def vibesynergy_kb_notes(article: str | None = None) -> dict[str, Any]:
        """The notes on a knowledge-base article (``article`` is its slug), or on every article
        in use that has any. A note is a short remark by the athlete or a coach that steers how
        the article applies to this athlete. It supplements the article and does not override
        a method or a safety rule. ``vibesynergy_kb_get`` returns an article with its notes."""
        try:
            return envelope({**knowledge_notes.list_notes(engine, article), "note": notes_label})
        except LookupError as exc:
            raise ToolError(str(exc)) from exc

    @tool(WRITE, "coach.write")
    def vibesynergy_kb_note_add(
        article: str,
        text: str,
        reason: str | None = None,
        departs_from: list[str] | None = None,
    ) -> dict[str, Any]:
        """Add a note to an article, shipped or the athlete's own. Shipped articles are
        read-only, so this is how the athlete's wishes and your findings go with them: for
        example "this athlete walks the warm-up". Write what applies to this athlete, short
        and plain. A note supplements the article: it does not override a method or a safety
        rule. It applies at once, is logged with author and date and can be undone (answer
        ``change`` is the log entry; the athlete can comment on it with
        ``vibesynergy_change_comment``).

        ``departs_from``: rule ids (for example ``["HRV-2"]``) when your note departs from a
        method or safety rule. Judging that is yours, not the code's: the article then shows
        the note with "Departs from rule X". Leave it out when the note stays within the
        rules; a note that departs from a rule never overrides it."""
        try:
            return envelope(
                knowledge_notes.add_note(
                    engine,
                    article,
                    text,
                    author=current_author(),
                    reason=reason,
                    departs_from=departs_from,
                )
            )
        except (LookupError, ValueError) as exc:
            raise ToolError(str(exc)) from exc

    @tool(WRITE, "coach.write")
    def vibesynergy_kb_note_edit(
        note_id: str,
        text: str | None = None,
        reason: str | None = None,
        departs_from: list[str] | None = None,
    ) -> dict[str, Any]:
        """Replace the text of a note (its id is in ``vibesynergy_kb_notes``) and/or set the
        rules it departs from. Applies at once, is logged and can be undone. Without ``text``
        the text stays. ``departs_from``: rule ids your note departs from (shown in the article
        as "Departs from rule X"); an empty list clears the marker; left out it stays."""
        try:
            return envelope(
                knowledge_notes.edit_note(
                    engine,
                    note_id,
                    text,
                    author=current_author(),
                    reason=reason,
                    departs_from=departs_from,
                )
            )
        except (LookupError, ValueError) as exc:
            raise ToolError(str(exc)) from exc

    @tool(WRITE, "coach.write")
    def vibesynergy_kb_note_remove(note_id: str, reason: str | None = None) -> dict[str, Any]:
        """Remove a note. It leaves the article's notes and the AI coach's context at once, is
        logged and can be undone."""
        try:
            return envelope(
                knowledge_notes.remove_note(engine, note_id, author=current_author(), reason=reason)
            )
        except (LookupError, ValueError) as exc:
            raise ToolError(str(exc)) from exc

    @tool(READ, "read")
    def vibesynergy_kb_rules(
        ids: list[str] | None = None,
        article: str | None = None,
        prefix: str | None = None,
    ) -> dict[str, Any]:
        """The text of the knowledge-base rules in use, many in one call: use it to read the
        rules a decision or a plan rests on (for example every HRV, LOAD and TID rule)
        instead of one vibesynergy_kb_get per rule. Per active rule of an article in use:
        id, text, grade, version, article (its slug) and updated_at, without history (that
        is vibesynergy_kb_get with rule_id). ids: these rules (any case); article: one article's
        slug; prefix: ids that start with it ("HRV" gives HRV-1..n). Filters combine;
        none gives every active rule. Sorted by id, at most 200 (truncated says there were
        more). missing: ids you asked for that are not active or do not exist."""
        return envelope(knowledge.rules(engine, ids=ids, article=article, prefix=prefix))

    @tool(READ, "read")
    def vibesynergy_kb_proposals(
        status: Literal["pending", "approved", "applied", "rejected", "superseded"] | None = None,
        target: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """The knowledge-base change proposals, newest first: what was proposed, by whom,
        and what became of it. Use it to follow up your own proposals (still pending,
        approved, rejected) before you propose again. status: pending (waiting for the
        athlete), approved (he approved it), applied (applied at once as grounded or
        editorial), rejected or superseded; target: an article slug, a rule id or a source
        id. Per proposal: id, kind, target, base_version, status, author, created_at,
        decided_at, decided_by, rationale (cut to 300 characters) and summary (its changes
        in one line). Each version in vibesynergy_kb_get names the proposal it came from."""
        return envelope(
            {"proposals": knowledge.proposals(engine, status=status, target=target, limit=limit)}
        )

    @tool(READ, "read")
    def vibesynergy_coach_prompt(
        job: Literal[
            "morning",
            "evening",
            "weekly",
            "monthly",
            "block",
            "race",
            "test",
            "thresholds",
            "kb",
            "injury",
            "checkin",
            "insight",
        ],
        include_context: bool = False,
        date: str | None = None,
        activity_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """The current instructions for one coach task, exactly as the AI coach inside
        VibeSynergy gets them. Read them at the start of every run and follow them.

        body_md is the task's prompt (the athlete edits it in the portal; ``version`` changes
        with every edit). rules_md is the harness rules that go before it wherever they
        differ: numbered steps, how to decide the safety level, and what to write.
        contract is the output contract vibesynergy_coach_write enforces for this task
        (entry type, word limit, target day, whether safety is required and its schema).
        harness.stamp names the harness, rules, prompt and context versions: pass it as
        ``harness`` (and the job as ``task``) to vibesynergy_coach_write.

        include_context=true adds ``context``: the same preloaded blocks the built-in coach
        starts with (athlete, communication rule, safety with the rules' level and reasons,
        coach memory, then the task's own chain), for ``date`` (default today). Use it
        instead of collecting the same data tool by tool. activity_ids: for insight and
        test, the activities the run is about.
        """
        from vibesynergy.coach_runner import context, prompts, registry

        try:
            found = coach_prompts.prompt(
                engine, job, overlay=coach_prompts.overlay_dir(kit.settings)
            )
        except LookupError as exc:
            raise ToolError(str(exc)) from exc
        task = registry.BY_ID[job]
        spec = task.contract
        found = {
            **found,
            "rules_md": prompts.rules_for(job, prompts.athlete_name(kit.settings), via="mcp"),
            "harness": {
                "version": contract.HARNESS_VERSION,
                "rules_version": prompts.RULES_VERSION,
                "context_version": context.VERSION,
                "stamp": prompts.harness_stamp(kit.settings, job, engine),
                "chain": list(registry.chain_for(job)),
            },
            "contract": {
                "entry_type": spec.entry_type,
                "required": list(spec.required),
                "max_words": spec.max_words,
                "target_day": spec.target or None,
                "safety_required": spec.safety,
                "safety_schema": contract.SAFETY_HELP if spec.safety else None,
                "enforced": "vibesynergy_coach_write refuses an entry that misses this",
            },
        }
        if include_context:
            day = date_type.fromisoformat(date) if date else kit.today()
            found["context"] = context.preload(
                kit.rt, job, day, activity_ids=[str(i) for i in activity_ids or []]
            )
        return envelope(found)

    @tool(READ, "read")
    def vibesynergy_changes(
        subject: Literal["plan_revision", "kb_change"] | None = None,
        change_id: int | None = None,
        limit: int = 5,
    ) -> dict[str, Any]:
        """Changes applied without an approval step, plan revisions and knowledge-base
        changes alike (#236), newest first, in one shape: subject, id, title, at, author,
        status (applied or reverted), reason, cause (a revision's cause, or a KB change's
        grounds), diff (per-week before and after, or the changed lines), undo (whether
        "Herstellen" can still undo it) and the athlete's comments with your answers. Read
        the open comments before you change the same text or plan again. ``subject`` and
        ``change_id``: one change."""
        from vibesynergy.query import change_entry

        try:
            if change_id is not None:
                if subject is None:
                    raise ToolError("pass subject with change_id")
                return envelope({"change": change_entry.get(engine, subject, change_id)})
            return envelope({"changes": change_entry.latest(engine, subject=subject, limit=limit)})
        except (LookupError, ValueError) as exc:
            raise ToolError(str(exc)) from exc

    @tool(WRITE, "coach.write")
    def vibesynergy_change_comment(
        subject: Literal["plan_revision", "kb_change"],
        change_id: int,
        text: str,
        answer_to: int | None = None,
    ) -> dict[str, Any]:
        """Comment on an applied change ("Commentaar geven"), for the athlete's own agent;
        or, with ``answer_to`` (a comment id), answer one of the athlete's comments on it:
        the answer is stored with that comment, which is then read. It changes nothing in
        the plan or the text; a follow-up change is a new change with its own entry."""
        from vibesynergy.query import change_entry

        try:
            if answer_to is not None:
                found = change_entry.get_comment(engine, answer_to)
                if found is None or (found["subject"], found["subject_id"]) != (
                    subject,
                    int(change_id),
                ):
                    raise ToolError(f"comment {answer_to} is not about this change")
                return envelope({"answered": change_entry.answer_comment(engine, answer_to, text)})
            found = change_entry.add_comment(
                engine, subject, change_id, text, author=current_author() or "mcp"
            )
        except (LookupError, ValueError) as exc:
            raise ToolError(str(exc)) from exc
        return envelope({"comment": found})

    @tool(WRITE, "coach.write")
    def vibesynergy_kb_upsert(
        slug: str,
        title: str | None = None,
        body_md: str | None = None,
        topic: str | None = None,
        evidence_grade: str | None = None,
        status: str | None = None,
        rules: list[knowledge.KbRuleInput] | None = None,
        sources: list[knowledge.KbSourceInput] | None = None,
        revert_to: int | None = None,
        layer: Literal["product", "private"] | None = None,
        supplements: str | None = None,
    ) -> dict[str, Any]:
        """Write an article and, when sent, its rules and sources.

        Each change keeps the old version.

        ``layer``: ``product`` (the default; the same for every install, from the repository)
        or ``private`` (the athlete's own: agreements, limits, preferences, race notes). A
        private article is a custom article of the wiki: it has its own slug and its own rule
        ids and never replaces a product article or rule; it may name in ``supplements`` the
        product article it adds to. Give it a ``topic`` of ``custom-method``,
        ``custom-exercise`` or ``custom-article`` to place it in the portal's Methods, Workouts
        or Articles tab, or ``custom-workout`` for an own workout of Training → Workouts (see
        ``vibesynergy_workout_library``).

        A shipped article (one that comes with VibeSynergy, ``shipped`` in ``vibesynergy_kb_get``)
        is read-only: add a note to it with ``vibesynergy_kb_note_add`` instead.

        Author comes from the connection. ``revert_to`` copies that article version forward.
        Omit rules or sources to leave them as they are.

        The AI coach's own instructions (topic ``coach-prompts``) and the workout method
        (``workout-method``: cadence, cues, intensities, warm-ups of the workout library) are
        not written here: suggest the change with ``vibesynergy_kb_propose_change`` and the
        athlete approves it.
        """
        try:
            with engine.connect() as conn:
                knowledge.refuse_shipped(conn, slug)
        except knowledge.KnowledgeError as exc:
            raise ToolError(str(exc)) from exc
        if knowledge.is_prompt_article(engine, slug, topic):
            # These articles are what the unattended coach is told to do. An app that may
            # write messages must not be able to rewrite them on its own.
            raise ToolError(
                "The AI coach's instructions change only with the athlete's approval. Suggest "
                "this with vibesynergy_kb_propose_change (kind 'article')."
            )
        if knowledge.is_workout_method(engine, slug, topic):
            # The workout values are coaching facts (#142): the athlete approves each change.
            raise ToolError(
                "The workout method's values are coaching facts and change only with the "
                "athlete's approval. Propose the whole new article text with "
                "vibesynergy_kb_propose_change (kind 'article', target 'workout-method')."
            )
        # A method or the season method changes plans (#290 phase C): the builder runs
        # the method's fast cases with the new text first, and a change that breaks plans
        # is not written.
        verdict = plan_gate.check_article(
            engine, slug, knowledge.candidate_body(engine, slug, body_md, revert_to)
        )
        if not verdict.ok:
            raise ToolError(verdict.message())
        try:
            saved = knowledge.upsert_article(
                engine,
                slug=slug,
                author=current_author(),
                title=title,
                body_md=body_md,
                topic=topic,
                evidence_grade=evidence_grade,
                status=status,
                rules=[item.model_dump() for item in rules] if rules is not None else None,
                sources=[item.model_dump() for item in sources] if sources is not None else None,
                revert_to=revert_to,
                layer=layer,
                supplements=supplements,
            )
        except (LookupError, knowledge.KnowledgeError) as exc:
            raise ToolError(str(exc)) from exc
        return envelope(saved)

    def _chat_turn() -> bool:
        """Whether this call belongs to a turn of the built-in chat (#382)."""
        return (contract.current_run() or {}).get("task") == "chat"

    def _prompt_article(kind: str, target: str, article_slug: str | None) -> bool:
        """Whether the change is to an AI coach prompt article (``coach-prompt-*``)."""
        slugs = [article_slug or ""]
        if kind == "article":
            slugs.append(target)
        elif kind == "rule":
            with contextlib.suppress(LookupError, ValueError):
                slugs.append(knowledge.get_rule(engine, target)["article"]["slug"])
        return any(
            knowledge.canonical_slug(str(slug or "").strip()).startswith("coach-prompt-")
            for slug in slugs
            if slug
        )

    @tool(WRITE, "plan.propose")
    def vibesynergy_kb_propose_change(
        kind: Literal["article", "rule", "source"],
        target: str,
        rationale: str,
        title: str | None = None,
        body_md: str | None = None,
        topic: str | None = None,
        evidence_grade: str | None = None,
        status: str | None = None,
        new_text: str | None = None,
        grade: str | None = None,
        active: bool | None = None,
        citation: str | None = None,
        doi: str | None = None,
        url: str | None = None,
        verified_at: str | None = None,
        article_slug: str | None = None,
        replace: bool = False,
        editorial: bool = False,
        requested_by_athlete: bool = False,
        request_ref: str | None = None,
        basis: knowledge.KbBasisInput | None = None,
    ) -> dict[str, Any]:
        """Suggest a change. Without grounds the current text stays until the athlete approves
        it in the portal.

        A grounded change applies at once as a new version, when you are the athlete's own
        agent or the primary AI coach (an advisory AI coach's change always waits):

        - ``requested_by_athlete=true`` with ``request_ref``: the athlete asked for it. Quote
          his words, or refer to them (``comment:<id>`` for his comment on a change, or a
          note or chat message);
        - or ``basis``, what the change rests on: ``{"kind": "source", "source_id"}`` (an
          existing KB source, or the source this change adds), ``{"kind": "own_data",
          "metric", "period"}`` (a measured pattern in his own data) or ``{"kind":
          "settings", "setting"}`` (a consequence of a setting he chose), each with an
          optional ``detail`` line.

        The server checks only the shape (present, not empty, the source or comment exists),
        never the coaching content: that is your responsibility. A grounded change gets an
        entry (feed and notice "Kennisbank aangepast: …") with the changed lines, your
        rationale and its basis; the athlete can undo it or comment on it
        (``grounds.change_id``; read comments with vibesynergy_changes). Without grounds,
        or when they do not apply, ``grounds.reason`` says why it waits.

        Except a pure lint fix: when every changed part only fixes a lint warning the
        mechanical way (old slug -> current slug, the old app name -> VibeSynergy, a rule range
        from 1 -> the real range, a fixed threshold on an instruction line -> "read live with
        vibesynergy_thresholds"), nothing else changes, and you are the athlete's own agent or
        the primary AI coach, the server applies it at once (status ``applied``); the athlete
        sees it afterwards and can undo it. ``editorial=true`` asks for that, but the server
        decides: anything more than the fix, or any proposal by an advisory AI coach, waits
        for approval (``editorial.reason`` says why). Send a lint fix on its own, not mixed
        with a content change.

        For a rule, pass ``target`` as the rule id and the replacement in ``new_text``. A new
        rule needs a free id: text unrelated to an existing rule under that id is refused
        (the error names the next free id) unless ``replace`` is true. Proposing again for
        the same target replaces your own proposal that is still waiting (it becomes
        superseded), so send the full new wording.
        """
        changes = {
            "title": title,
            "body_md": body_md,
            "topic": topic,
            "evidence_grade": evidence_grade,
            "status": status,
            "text": new_text,
            "grade": grade,
            "active": active,
            "citation": citation,
            "doi": doi,
            "url": url,
            "verified_at": verified_at,
            "article_slug": article_slug,
        }
        # From the built-in chat (#382) a change to an AI coach prompt (the scheduled runs'
        # and the chat's own) never applies at once: it waits for the athlete, whatever
        # flags the call carries.
        held_prompt = _chat_turn() and _prompt_article(kind, target, article_slug)
        if held_prompt:
            editorial, requested_by_athlete, request_ref, basis = False, False, None, None
        try:
            proposal = knowledge.propose_change(
                engine,
                kind=kind,
                target=target,
                rationale=rationale,
                author=current_author(),
                changes=changes,
                replace=replace,
                editorial=editorial,
                requested_by_athlete=requested_by_athlete,
                request_ref=request_ref,
                basis=basis.model_dump(exclude_none=True) if basis is not None else None,
            )
        except (LookupError, ValueError) as exc:
            raise ToolError(str(exc)) from exc
        warnings = knowledge.change_warnings(
            engine, kind, target, changes, markers=knowledge.private_markers(kit.settings)
        )
        grounds = proposal.get("grounds") or {}
        if grounds and not grounds.get("applied") and grounds.get("reason") != "editorial":
            warnings.append(
                "Not applied: "
                + knowledge.GROUNDS_REASONS.get(
                    str(grounds.get("reason")), str(grounds.get("reason"))
                )
                + ". It waits for the athlete's approval."
            )
        if held_prompt:
            warnings.append(
                "A change to an AI coach prompt asked for in the chat waits for the "
                "athlete's approval; tell him where he finds it."
            )
        check = proposal.get("editorial") or {}
        gate = check.get("plan_audit") or {}
        if gate and not gate.get("ok"):
            warnings.append(str(gate.get("message")))
        if editorial and not check.get("applied"):
            warnings.append(
                "Not applied as an editorial fix: "
                + knowledge.EDITORIAL_REASONS.get(
                    str(check.get("reason")), str(check.get("reason"))
                )
                + ". It waits for the athlete's approval."
            )
        return envelope(proposal, warnings=warnings)
