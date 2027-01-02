"""Names vulture cannot see being used (#202). CI runs ``vulture`` over ``src`` and this file
(settings in pyproject.toml, ``[tool.vulture]``); a name here counts as used.

Keep it honest: add a name only when something outside plain Python calls it (a framework,
an entry point, a signature that must match), or under "Known leftovers" with the issue
that removes it. Tests do not count as a caller: code only tests use is dead code.
Alembic migrations are excluded in pyproject.toml; route, MCP-tool and CLI functions are
ignored by their decorators there.
"""

# ruff: noqa: B018, F821
# fmt: off

# --- Frameworks call these --------------------------------------------------------------

# Pydantic reads model_config on every model.
_.model_config
# An open page still sends its distance with a gear service; it is accepted, not used (#1227).
_.km_now
# SQLAlchemy TypeDecorator (store/types.py): its hooks, class attributes and signature.
_.impl
_.cache_ok
_.process_bind_param
_.process_result_value
_.dialect
# The MCP SDK's OAuth provider protocol (api/oauth.py): the SDK calls these.
_.register_client
_.authorize
_.load_authorization_code
_.exchange_authorization_code
_.load_refresh_token
_.exchange_refresh_token
_.revoke_token
# uvicorn's Server (cli/server.py, cli/main.py): it reads should_exit and calls
# capture_signals.
_.should_exit
_.capture_signals
# Typer passes --version as a parameter; its eager callback does the work (cli/main.py).
_.show_version
# sqlite3's authorizer callback takes five arguments (query/sql.py).
_.arg2
# sqlite3 reads a connection's row_factory (query/plan_audit.py).
_.row_factory
# The fresh-install KB of the plan audit tests, and the gate's raising form for the product
# seed sync (#290 phase C; tests/test_plan_audit.py, tests/test_plan_gate.py).
_.fresh_install
_.refuse_if_worse
# Source plugins, loaded through the entry points in pyproject.toml.
_.CalDAVSource
_.DemoSource
_.FilesSource
_.GarminBackupSource
_.GarminExportSource
_.RunSynergySource

# --- Read by name: dataclass and pydantic fields, getattr -------------------------------

# Record fields (model.py), filled by the sources and stored with asdict().
_.tz_offset_s
_.sub_sport
_.calories
_.aerobic_te
_.anaerobic_te
_.deep_s
_.light_s
_.rem_s
_.awake_s
_.plan_type
_.time_created
_.manufacturer
_.product
_.serial_number
_.workout_doc
# Request and document fields that pydantic fills and dumps.
_.distance_km
_.instructions
_.tone
_.imported_digest
# Catalogue and threshold-test fields, serialised as a whole.
_.daily_agg
_.higher_is_better
_.ftp_factor
_.run_lthr_last_min
_.step_match
_.distance_match
_.hold_s
_.default_on
# intervals.icu client: _pace() reads the attribute by its name; the key is kept with it.
_._last_write
_._api_key

# --- Tables kept until the separate drop step (#202: no table is dropped here) ----------

_.coaching_override
_.coaching_rule
_.publication_mirror
_.icu_checkin_push

# --- Used outside src: tools/ scripts and the i18n guard --------------------------------

_.usual_window  # tools/sleep_check_replay.py
_.check_set  # tools/import_exercise_pictures.py
_.UI_STRINGS  # the i18n catalogue guard reads the OAuth page's strings

# --- Known leftovers: no caller in src, not part of #202 ---------------------------------
# Remove these in a follow-up (with the tests that only test them), then drop them here.

_.AUDIENCES  # releases.py
_.radius_m  # query/brouter.py: read by tests/test_brouter.py
_.redirect_request  # query/brouter.py: urllib calls it
req  # query/brouter.py: the signature urllib expects
newurl  # query/brouter.py: the signature urllib expects
_.media_transfer  # store/schema.py: the upload transfer table, used by media PR 3 (#624)
_.media_upload_chunk  # api/app.py: route handler (#624)
_.TITLE  # query/workout_method.py
_.read_marker  # query/kb_seeds.py: read by tests/test_kb_used_for.py
_.humour  # query/coach.py: the policy field, read through the payload
_.strictness  # query/coach.py: the policy field, read through the payload
_.coach_profile_custom  # portal/routes/coach.py: a route
_.single_language  # query/kb_seeds.py: read by tests/test_kb_language.py
_.en_pending  # query/kb_seeds.py: read by tests/test_kb_language.py
_._connectapi  # sources/garmin/personal.py: garminconnect reads it
_._token_expires_soon  # sources/garmin/personal.py: garminconnect calls it
_.get_api_headers  # sources/garmin/personal.py: garminconnect calls it

# Plan templates (docs/design/plan-templates.md): used by the plan builder from step 5 on.
size_for
outlook
start_of
days_off
_.ConnectionCls  # core/openid_client.py: urllib3 reads it
_.pool_classes_by_scheme  # core/openid_client.py: urllib3 reads it
_._new_conn  # core/openid_client.py: urllib3 calls it
_.trust_env  # core/openid_client.py: requests reads it

# The plan site (docs/design/plan-site.md): what its pages and files read, from the next step of
# #1190 on. Take a name out when a page or a file uses it.
_.each_side
_.rest_s
_.kind_name
_.minutes_by
_.load_by
_.ranges
_.longest_week
_.legend
_.glossary
