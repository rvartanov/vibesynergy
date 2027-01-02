from pathlib import Path

from typer.testing import CliRunner

from vibesynergy.cli.main import app

runner = CliRunner()


def run(*args: str):
    result = runner.invoke(app, list(args))
    assert result.exit_code == 0, result.output
    return result.output


def test_init_sync_status(env) -> None:
    assert "schema at revision 0119" in run("init")
    assert "revision 0119" in run("init")  # idempotent
    out = run("sync", "demo", "--start", "2026-03-01", "--end", "2026-03-03")
    assert "demo.daily" in out and "ok" in out
    status = run("status")
    assert "demo.daily" in status and "Raw archive" in status


def test_commands_refuse_unmigrated_db(env) -> None:
    result = runner.invoke(app, ["status"])
    assert result.exit_code == 1
    assert "vibesynergy init" in result.output


def test_queue_then_worker(env) -> None:
    run("init")
    # A whole week: the demo data has days without a workout, and two of those in a row give
    # no figures to work out.
    assert "job 1" in run("sync", "demo", "--days", "7", "--queue")
    assert "already queued" in run("sync", "demo", "--days", "7", "--queue")
    assert "ran 2 jobs" in run("worker", "--once")  # the sync, then the figures of its data
    assert "done" in run("jobs")


def test_mcp_token_scopes_change_without_reissuing(env) -> None:
    from sqlalchemy import select

    from vibesynergy.store.schema import audit_log, mcp_pat

    run("init")
    created = run("mcp", "token", "create", "agent", "--scope", "read", "--scope", "sql")
    token = next(
        line.strip() for line in created.splitlines() if line.strip().startswith("vit_pat_")
    )
    from vibesynergy.core.config import load_settings
    from vibesynergy.runtime import Runtime

    rt = Runtime.open(load_settings())
    try:
        with rt.engine.connect() as conn:
            before = conn.execute(select(mcp_pat).where(mcp_pat.c.name == "agent")).one()
        assert before.scopes == ["read", "sql"]
        assert before.token_hash
        listed = run("mcp", "token", "scopes", "agent", "--add", "plan.write", "--remove", "sql")
        assert listed.strip().split() == ["read", "plan.write"]
        assert token not in listed
        with rt.engine.connect() as conn:
            after = conn.execute(select(mcp_pat).where(mcp_pat.c.name == "agent")).one()
            audit = conn.execute(
                select(audit_log.c.detail).where(audit_log.c.action == "oauth.pat.scopes")
            ).scalar_one()
        assert after.token_hash == before.token_hash
        assert after.scopes == ["read", "plan.write"]
        assert audit["before"] == ["read", "sql"]
        assert audit["after"] == ["read", "plan.write"]
        assert token not in str(audit)
        unknown = runner.invoke(app, ["mcp", "token", "scopes", "agent", "--add", "nope"])
        assert unknown.exit_code == 1
        assert "unknown scope" in unknown.output
        empty = runner.invoke(
            app,
            ["mcp", "token", "scopes", "agent", "--remove", "read", "--remove", "plan.write"],
        )
        assert empty.exit_code == 1
        assert "at least one" in empty.output
        with rt.engine.connect() as conn:
            kept = conn.execute(select(mcp_pat.c.scopes, mcp_pat.c.token_hash)).one()
        assert kept.scopes == ["read", "plan.write"]
        assert kept.token_hash == before.token_hash
    finally:
        rt.close()


def test_mcp_client_scopes_only_narrow_live_tokens(env) -> None:
    """#303: removing a permission narrows each live token from its own scopes, never from
    what the app asked for at registration; adding one never widens a live token."""
    from datetime import timedelta

    from sqlalchemy import select

    from vibesynergy.core.timeutil import utc_now
    from vibesynergy.store.schema import audit_log, oauth_client, oauth_grant

    run("init")
    from vibesynergy.core.config import load_settings
    from vibesynergy.runtime import Runtime

    rt = Runtime.open(load_settings())
    now = utc_now()
    asked = "read sql publish plan.write"  # what the app registered for
    granted = ["read", "sql"]  # what the owner ticked at consent
    try:
        with rt.engine.begin() as conn:
            conn.execute(
                oauth_client.insert().values(
                    client_id="app-1",
                    info={"client_id": "app-1", "client_name": "App", "scope": asked},
                    created_at=now,
                    approved_at=now,
                    granted_scopes=granted,
                )
            )
            for token_hash, kind, scopes, used, expires in (
                ("live-a", "access", granted, None, now + timedelta(hours=1)),
                ("live-r", "refresh", granted, None, now + timedelta(days=30)),
                ("only-sql", "access", ["sql"], None, now + timedelta(hours=1)),
                ("used-r", "refresh", granted, now, now + timedelta(days=30)),
                ("old-a", "access", granted, None, now - timedelta(hours=1)),
            ):
                conn.execute(
                    oauth_grant.insert().values(
                        token_hash=token_hash,
                        kind=kind,
                        client_id="app-1",
                        data={"scopes": scopes},
                        expires_at=expires,
                        created_at=now,
                        used_at=used,
                    )
                )
        listed = run("mcp", "scopes", "app-1", "--remove", "sql")
        assert listed.split("\n")[0].split() == ["read"]
        with rt.engine.connect() as conn:
            client = conn.execute(select(oauth_client)).one()
            grants = {r.token_hash: r for r in conn.execute(select(oauth_grant)).all()}
            audit = conn.execute(
                select(audit_log.c.detail).where(audit_log.c.action == "oauth.client.scopes")
            ).scalar_one()
        assert client.granted_scopes == ["read"]
        assert client.info["scope"] == "read publish plan.write"
        assert grants["live-a"].data["scopes"] == ["read"]
        assert grants["live-r"].data["scopes"] == ["read"]
        assert grants["only-sql"].used_at is not None  # nothing left: the token ends
        assert grants["used-r"].data["scopes"] == granted
        assert grants["old-a"].data["scopes"] == granted
        assert audit["before"] == granted and audit["after"] == ["read"]
        assert audit["tokens"] == 2 and audit["ended"] == 1

        # Adding only lets the app ask for it at its next approval.
        added = run("mcp", "scopes", "app-1", "--add", "diary.write")
        assert added.split("\n")[0].split() == ["read"]
        assert "next approval" in " ".join(added.split())
        with rt.engine.connect() as conn:
            client = conn.execute(select(oauth_client)).one()
            live = conn.execute(
                select(oauth_grant.c.data).where(oauth_grant.c.token_hash == "live-a")
            ).scalar_one()
        assert client.granted_scopes == ["read"]
        assert "diary.write" in client.info["scope"].split()
        assert live["scopes"] == ["read"]

        everything = runner.invoke(app, ["mcp", "scopes", "app-1", "--remove", "read"])
        assert everything.exit_code == 1
        assert "revoke the app" in " ".join(everything.output.split())
        missing = runner.invoke(app, ["mcp", "scopes", "nope", "--add", "read"])
        assert missing.exit_code == 1
        assert "No approved app" in missing.output
    finally:
        rt.close()


def test_unknown_source(env) -> None:
    run("init")
    result = runner.invoke(app, ["sync", "nope"])
    assert result.exit_code == 1 and "unknown source" in result.output


def test_backfill_month_by_month(env) -> None:
    run("init")
    out = run("backfill", "demo", "--start", "2026-01-30", "--end", "2026-03-02")
    assert "2026-01-30..2026-01-31: 2 ok" in out and "2026-03-01..2026-03-02: 2 ok" in out


def test_import_files_command(env, tmp_path) -> None:
    from fitgen import activity_fit, utc

    run("init")
    (tmp_path / "ride.fit").write_bytes(activity_fit(utc(2015, 4, 1, 9, 0, 0), 5))
    out = run("import", "files", str(tmp_path / "ride.fit"))
    assert "files.fit" in out and "ok" in out
    assert "files.fit" in run("status")


def test_secret_link_cli_is_gone(env) -> None:
    run("init")
    assert runner.invoke(app, ["mcp", "--secret-url"]).exit_code == 2
    assert runner.invoke(app, ["mcp", "path", "list"]).exit_code == 2


def test_mcp_oauth_url_and_passphrase(env, monkeypatch) -> None:
    from tests_helpers import add_public_url

    add_public_url(env)
    run("init")
    out = run("mcp", "--url")
    assert "https://server.example.ts.net/mcp" in out and "Coach apps" in out
    line = next(line for line in out.splitlines() if "/mcp" in line)
    assert line == "https://server.example.ts.net/mcp"  # one line, copyable
    answers = iter(["short", "short"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    result = runner.invoke(app, ["mcp", "set-passphrase"])
    assert result.exit_code == 1 and "at least 12" in result.output
    answers = iter(["correct horse battery", "correct horse battery"])
    assert "Passphrase set" in run("mcp", "set-passphrase")
    assert "set-passphrase" not in run("mcp", "--url")


def test_mcp_token_create_duplicate_name_reports_clean_error(env) -> None:
    run("init")
    out = run("mcp", "token", "create", "ci-agent")
    token = next(line for line in out.splitlines() if line.startswith("vit_pat_"))
    assert "Coach apps" in out and token.startswith("vit_pat_")
    result = runner.invoke(app, ["mcp", "token", "create", "ci-agent"])
    assert result.exit_code == 1
    assert "name already used" in result.output
    assert "IntegrityError" not in result.output
    assert "token_hash" not in result.output


def test_init_with_email_makes_the_account_and_a_first_login_link(env) -> None:
    out = run("init", "--email", "Athlete@Example.com")
    assert "Account created for athlete@example.com" in out and "/login#link=" in out
    again = run("init", "--email", "other@example.com")
    assert "Account created" not in again  # one account per installation
    link = run("login-link")
    assert "Login link for athlete@example.com" in link and "/login#link=" in link


def _reset_token(out: str) -> str:
    return out.split("/login#reset=")[1].split()[0]


def test_password_reset_clears_lockout_and_link_works_once(env, runtime) -> None:
    from vibesynergy.query import auth

    run("init", "--email", "athlete@example.com")
    acc = auth.account(runtime.engine)
    for _ in range(auth.MAX_FAILURES_CLIENT):  # the hard lock of this client address
        auth.note_attempt(runtime.engine, acc["email"], "1.2.3.4", False)
    assert auth.locked(runtime.engine, acc["email"], "1.2.3.4")
    out = run("password-reset")  # no mail set up: the link is shown
    assert "lockout is cleared" in out and "/login#reset=" in out
    assert not auth.locked(runtime.engine, acc["email"], "1.2.3.4")
    token = _reset_token(out)
    assert auth.use_token(runtime.engine, token, "reset") == acc["id"]
    assert auth.use_token(runtime.engine, token, "reset") is None
    from sqlalchemy import select

    from vibesynergy.store.schema import audit_log

    with runtime.engine.connect() as conn:
        rows = conn.execute(select(audit_log.c.actor, audit_log.c.action)).all()
    assert ("cli", "auth.reset.cli") in [tuple(r) for r in rows]


def test_password_reset_keeps_or_resets_the_second_step(env, runtime) -> None:
    from vibesynergy.query import auth

    run("init", "--email", "athlete@example.com")
    acc = auth.account(runtime.engine)
    auth._set_mfa(runtime.engine, acc["id"], totp=True)
    out = run("password-reset", "--show")
    assert "second step stays on" in out
    assert auth.methods(auth.account(runtime.engine)) == ["totp"]
    out = run("password-reset", "--reset-mfa")
    assert "second step is off" in out
    assert auth.methods(auth.account(runtime.engine)) == []


def test_password_reset_needs_an_account(env) -> None:
    run("init")
    assert runner.invoke(app, ["password-reset"]).exit_code == 1


def test_init_demo_and_database_backups(env, tmp_path) -> None:
    assert "Demo source on" in run("init", "--demo")
    assert "[sources.demo]" in env.read_text()
    assert "backed up" in run("db", "backup")
    assert list((tmp_path / "data" / "backups").glob("backup-*.sqlite"))
    # Nothing pending: no backup before the upgrade.
    upgraded = run("db", "upgrade", "--backup")
    assert "backed up" not in upgraded
    assert "not up to date" not in upgraded  # the KB seeds follow an upgrade (#451)
    assert not list((tmp_path / "data" / "backups").glob("before-update-*.sqlite"))


def test_an_upgrade_says_when_the_knowledge_base_failed(env, monkeypatch) -> None:
    from vibesynergy.query import kb_seeds, knowledge

    run("init")

    def fail(engine):
        raise OSError("disk I/O error [/x]")

    with monkeypatch.context() as patch:
        patch.setattr(knowledge, "repair_index", fail)
        # Exit code 0: an updater would put the previous version back on another code (#1004).
        out = run("db", "upgrade")
        assert f"WARNING: {kb_seeds.NOT_UPDATED}. The database itself is upgraded." in out
        assert "search index: OSError: disk I/O error [/x]" in out
        synced = runner.invoke(app, ["kb", "sync", "--apply"])
        assert synced.exit_code == 1 and kb_seeds.NOT_UPDATED in synced.output
    assert kb_seeds.NOT_UPDATED not in run("db", "upgrade")
    # The deploy workflow looks for the same words.
    workflow = Path(__file__).parents[1] / ".github" / "workflows" / "deploy.yml"
    assert f"grep -q '{kb_seeds.NOT_UPDATED}'" in workflow.read_text(encoding="utf-8")


def test_plan_create_starts_a_plan_that_vibesynergy_leads(env) -> None:
    run("init")
    out = run("plan", "create", "Spring race 2027", "--start", "2026-11-02", "--end", "2027-06-13")
    assert '"plan_id": "spring-race-2027"' in out
    # There is no plan source switch any more: VibeSynergy is the only source (#111).
    gone = runner.invoke(app, ["plan", "source"])
    assert gone.exit_code != 0
    assert '"added": []' in run("plan", "import-races", "--dry-run")
    again = runner.invoke(
        app, ["plan", "create", "Spring race 2027", "--start", "2026-11-02", "--end", "2027-06-13"]
    )
    assert again.exit_code != 0 and "already exists" in again.output


def test_version_details_show_the_release_evidence() -> None:
    import json

    from vibesynergy.cli.main import app

    plain = runner.invoke(app, ["version"])
    assert plain.exit_code == 0 and len(plain.output.split()) == 1  # one word, as before
    out = runner.invoke(app, ["version", "--json"])
    data = json.loads(out.output)
    assert {"version", "commit", "packages", "packages_digest"} <= set(data)
    shown = runner.invoke(app, ["version", "--details"])
    assert "packages" in shown.output and data["packages_digest"] in shown.output
