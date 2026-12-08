# v3.10.1 — Saved question answers and reset numbering

- Opening a saved question or favorite from `/menu` now opens the existing My Answers renderer, with the question, the viewer's own live replies, inline original-question and reply links, paging, Refresh and Back to the same collection. Other participants' messages and deleted messages remain excluded. Removing a collection item is still possible from the collection list.
- Public Save / Unsave and Favorite / Unfavorite continue to toggle only the acting participant's collection. Their private confirmation now contains exactly the action title (Saved, Unsaved, Favorited or Unfavorited), question and two-state summary, with only the two personal toggle buttons. No redundant success notice or navigation buttons; errors still appear when necessary. Discord public button labels remain shared; use the personal panel for individual labels. Dismiss the private response to close it.
- Owner Participant Collections places the inline original-message link beside the numbered Saved question or Favorited question heading, with the question below. Legacy saved-reply items retain their label and reply link. Collection searches accept `#number` and `pool:ID`.
- Posting numbers are now a contiguous chronological sequence for remaining posts. Full reset returns the counter to zero so the next real post is #1; partial reset compacts the remaining numbers. Startup migration corrects counters and gaps left by earlier releases automatically. This supersedes v3.8's no-reuse numbering rule. Message IDs, pool IDs, question locks, schedule, surviving replies and collections stay unchanged. Existing audit logs retain their historical event numbering and original message identifiers; they are not rewritten to reflect later resets.
- Validation: 399 tests discovered, 398 passed, one optional live PostgreSQL integration test skipped. Eight new passing regression tests; four old test expectations updated for the changed UI and numbering contract. Real SQLite persistence and simulated Discord interactions; live Discord, PostgreSQL and device rendering are still pending. No new variables, no manual database reset.

---

# v3.10.0 — Lock completed question posts

- Only the latest successfully committed question is interactive. Scheduled, manual, replacement and reconciled deliveries close the previous question. Test posts and failed deliveries do not close it. All six public controls (or five in non-vote modes) are disabled on closed posts; stale public vote, menu, save and favorite interactions are rejected server-side, including delayed bookmark toggles from the question's private shortcut. Historical votes and counts are retained; queued replacement requests on superseded posts cannot trigger another question. Resetting the newest post does not reopen an older post.
- Older posts are automatically synchronized using the existing paced maintenance queue on upgrade; the just-completed post is refreshed immediately after successful delivery, with transient edit failures queued for retry. Discord permissions and rate limits can delay visible button changes; state checks already prevent stale interactions. Native Discord replies and reactions are not controlled by bot buttons. Personal history and existing saved-item management through `/menu` remain available, and answer tracking and archive authorization are unchanged.
- Validation: 391 tests discovered, 390 passed, 1 optional live PostgreSQL test skipped. Nine new passing tests plus one previous expectation updated to disallow undo after closure. Simulated Discord and actual SQLite, not a live deployment. No new variables or database reset.

---

# v3.9.9 — Participant Collections repair

- `/owner` → Participant Collections → View collections now opens a dedicated owner-only participant picker and read-only collection view. The owner's own saved items and favorites require no sharing setting; another participant's collection requires their agreed sharing choice recorded in Data Administration. A private collection stays on a named private-state screen, with a Data Administration shortcut, Refresh and Back. Staff cannot access this view even if given broad permissions.
- Separate All, Saved Items and Favorites tabs, visible item counts, pagination, search, Refresh, posting numbers and inline original-message links. Distinguishes genuinely empty collections, no search matches and records that cannot be displayed. Resolves missing channel cache entries with bounded Discord lookups; checks guild, View Channel and Read Message History permissions and rechecks sharing after asynchronous lookups. Existing collection records are read directly; no automatic changes to sharing settings, stored items, answers, archives, schedules or questions.
- The earlier generic browser returned to the owner home on a private collection error and silently excluded uncached channels. The supplied report does not establish why the owner's live collection is empty; this release makes the remaining empty/inaccessible states explicit. If it reports zero stored items despite a successful save, compare the personal collection and owner view after saving a question once.
- Validation: 382 tests discovered, 381 passed, one optional live PostgreSQL test skipped. Eight new passing tests cover actual save/favorite handler to owner display, SQLite restart, private-state navigation, authorized sharing, filtering, missing channels, revocation during lookup and staff access. Simulated Discord only; live Railway and PostgreSQL verification pending. No new variables or reset.

---

# v3.9.8 — Historical button synchronization and API pacing

- Startup queues only question posts without a matching, durably confirmed component signature. A successful fresh read or edit records the signature in the existing state; newly sent messages use the returned Discord components as their initial signature. Existing posts are verified once and unchanged layouts are not PATCHed. Later vote changes and layout revisions remain eligible for refresh.
- Background question-button maintenance runs every 15 seconds instead of every 3 seconds, yields when the state lock is busy, and processes at most one question layout per pass. Reset-message cleanup also runs on this slower maintenance interval. Failed transient refreshes retry after 30 seconds without blocking ready jobs. Discord library rate-limit handling and error logging remain enabled. User-triggered vote updates still execute immediately; stale interaction snapshots do not defeat a required counter update. No promise of zero Discord 429s, especially during the initial historical upgrade or rapid manual actions.
- Preserve the active schedule, next due date, all existing questions, archive, sharing permissions, database and encryption key. No new Railway variables or database reset. The supplied v3.9.7 startup logs report an active schedule with 28 days remaining and next due December 9, 2026 at 00:01 Eastern; whether December 8 was delivered is not proven by those lines. Tracking remains 1/2 until the other participant's agreed settings are recorded.
- Validation: 374 tests discovered, 373 passed, 1 optional live PostgreSQL test skipped. Six new regression tests, plus one existing expectation updated for the extra durable layout checkpoint. Python compilation and ZIP integrity checked. Local simulated Discord transport and real SQLite only; no live deployment or measured 429 reduction yet. Genuine warnings and errors are not suppressed.

---

# v3.9.7 — Interaction and scheduler repair

Implemented: independent vote acknowledgement, cancel-before-dispatch, stable personal bookmark controls, honest shared toggle labels, bounded send/reconciliation, scheduler status and heartbeat, prepared-delivery recovery and explicit handling of blocked or failed sends. No question pool, privacy or archive changes.

Validation: 368 discovered tests, 367 passed, 1 skipped (live PostgreSQL). Discord transport tests use doubles, not a live client; actual production outage cause is unconfirmed. All previous intentional behavior changes have corresponding updated expectations. No new variables.

---

# v3.9.6 — Reversible votes and fresh private menus (current)

- Each public vote button toggles its own pending selection on a second press. Uncomfortable adds its own vote and (in Vote Skip mode) an implied skip vote. Removing Uncomfortable also removes its implied skip, but preserves an independent skip cast first under v3.9.6. Removing an effective skip clears any linked Uncomfortable vote. Postpone toggles separately; the existing seven-day duration and thresholds remain unchanged. Already queued or posted replacements are not reversed. Earlier combined votes lack the new provenance field and are treated as implied skips when Uncomfortable is removed. Vote changes persist and are logged as existing undo actions; other participants' votes remain intact.
- Force-refresh the public vote components after processing a click so an older interaction snapshot cannot prevent the displayed count from reverting. Existing menu-preservation behavior for voting remains.
- Explicit /menu, /owner and daily My Menu openings retire the previous private panel and create a fresh ephemeral response at the most recent position, rather than editing a message higher in the channel. Direct public Save/Favorite clicks also toggle the stored personal state immediately and open a fresh private control with the corresponding Save/Unsave and Favorite/Unfavorite labels. Discord public message components have one shared label for all viewers; they cannot be relabeled per client through a bot. No public saved state is exposed. Within a private menu, navigation edits the current response; it does not keep creating messages. Expired private messages may be impossible to delete via Discord, but their old controls are no longer active.
- Removed the duplicated Save/Unsave and Favorite/Unfavorite shortcuts from the daily question My Menu landing page. The public buttons, personal quick collection panel, and existing history and collection controls remain available.
- 356 tests discovered, 355 passed, one optional real PostgreSQL test skipped. Eleven new passing regressions, with prior changed UI expectations updated. Live Discord rendering, PostgreSQL and Railway deployment remain unverified. No additional environment variables or database reset. Keep the existing v3.9.5 deployment settings, DATABASE_URL and ANSWER_ARCHIVE_KEY. No archive, consent, question pool, or startup lifecycle changes. Startup identifies v3.9.6.

---

# v3.9.5 — Safe worker handoff and clean startup (historical)

- PostgreSQL single-worker protection uses the same advisory lock and the same session as before. Startup waits for a busy lock every five seconds, for at most 120 seconds, instead of crashing repeatedly. No state reads, migrations, writes or Discord connection occur before acquisition. SQL, authentication and connection errors are not converted into a busy-lock retry. A persistently occupied lock exits nonzero with an explicit error; no forced unlock or duplicate worker is allowed. Initialization failure closes the connection.
- SIGTERM/SIGINT request shutdown. The gateway and periodic workers stop, in-flight database writes finish before cancellation releases their async lock, and the database session closes after the event loop and its executor shut down. The session lock is released by PostgreSQL on close. If Railway force-kills a worker, PostgreSQL releases the lock when its connection ends. The existing pending-send recovery remains unchanged.
- Railway logs are emitted as single-line structured JSON on stdout with actual severity (`info`, `warn`, `error`) and full exception tracebacks. Railway treats unstructured stderr as errors, even Python INFO messages; this change correctly classifies them, not suppresses them. Actual failures still log as errors and fail startup where applicable. See https://docs.railway.com/observability/logs#structured-logs.
- Requirements use discord.py's official voice dependency extra (>=2.7,<3) to install PyNaCl and davey; Docker checks the imports of both packages and the other runtime dependencies during its build. No voice features, permissions or gateway intents are added. See https://github.com/Rapptz/discord.py/blob/master/pyproject.toml.
- Railway: keep one replica, serverless off, no HTTP healthcheck for this Discord-only worker, `RAILWAY_DEPLOYMENT_OVERLAP_SECONDS=0`, and change `RAILWAY_DEPLOYMENT_DRAINING_SECONDS` from `0` to `30` to allow graceful SIGTERM shutdown. See https://docs.railway.com/deployments/deployment-teardown. Keep the existing direct PostgreSQL DATABASE_URL, ANSWER_ARCHIVE_KEY, and all bot settings. No new required variable or schema migration; do not reset the database. No configuration changes were applied to the live Railway service.
- Startup reports `Bot v3.9.5 ready` and the archive status; tracking 1/2 means one participant has not enabled channel tracking. Record their agreed sharing choice under /owner > Data Administration if needed; no forced tracking change. SSH shell-start entries are normal Railway events, not bot errors.
- Local verification: 345 tests discovered, 344 passed, one optional real PostgreSQL test skipped; 14 new passing tests and one optional integration test. The PostgreSQL handoff is simulated locally; SQLite persistence and cancellation of an actual thread-backed write are tested. Discord.py, PostgreSQL driver, voice dependencies and Docker build cannot be verified here (no package distribution access or live test DB). The first deployment replacing v3.9.4 may still briefly wait for the old worker. For a dedicated disposable PostgreSQL integration environment, set GTK_TEST_POSTGRES_URL and run tests/test_v395.py through unittest discovery; this is a test-only variable, not a Railway requirement. No live deployment performed. Historical error entries already in Railway will remain; genuine new failures must remain visible.

---

# v3.9.4 — Cleaner answer history and voting (historical)

- `/owner` → Questions & Answers and `/menu` → My Answers now place the original question link inline beside the question number. Each live reply keeps its inline link. Removed duplicate Open Question/Open Reply/Open Message and per-reply History buttons from these two screens, plus the routine history footer. Only Previous, Next, Refresh, Home, Back and Close remain. Owner revision content is rendered inline and paginated, including long retained revisions and deleted messages. Existing archive diagnostics still appear if storage is unhealthy. Deleted replies do not have dead links.
- Uncomfortable to Answer and Postpone Question display persistent distinct-participant counters. In Vote Skip mode, Uncomfortable counts toward both its own counter and Vote Skip; an ordinary skip vote only affects Vote Skip. Postpone has its own vote counter and does not cast a skip vote. Repeated clicks by the same person do not increase vote counts. The threshold follows the configured skip mode: one person in One Person mode; two people in Both People or Vote Skip mode. Existing historical decline records seed the new uncomfortable counters; new postpone counters start at zero. Postpone now uses a seven-day return interval after the threshold, replacing the former duration picker. Replacements do not consume a scheduled day. Undo before replacement clears the user's pending votes. If a send is pending or a replacement cannot be selected, the bot does not promise a replacement has been sent.
- A successful vote does not overwrite an already open private menu. Without an open menu, feedback is short and offers Undo. Removed the lengthy vote/sharing explanation from the action response. General log entries remain generic; permission-filtered named history is unchanged, with Postpone added to action filtering.
- Save and Favorite are atomic personal toggles on repeated public taps. Private controls switch between Save/Unsave and Favorite/Unfavorite; list shortcuts also use these labels. Discord public component labels are shared, so the public buttons retain the neutral Save and Favorite names; another person's saved state is never exposed or modified. The existing private panel is reused where available.
- Keep the existing database, ANSWER_ARCHIVE_KEY and all Railway variables. Archive scope, encryption, 30-day retention, 20-version cap, data request handling, question pool, history repair and sharing controls are unchanged. Existing tracked question buttons are refreshed through the existing startup refresh queue; reopen stale private menus after redeployment. Startup reports `Bot v3.9.4 ready`.
- 330 local tests pass, including 12 new regressions. Prior tests whose UI expectations changed were updated. Python syntax and ZIP integrity checks are included in packaging. Discord interactions are simulated; live Discord, Railway, PostgreSQL and phone rendering remain unverified.

---

# v3.9.3 — Owner archive capture and diagnostics (historical)

- Fixed the case where background history recovery indexes a message reference before the live message-create handler: the live event now captures the original independently of whether indexing was new. Repeated create events cannot overwrite captured versions. Owner IDs are normalized consistently with bot startup. Archive deletion mutations count as changes even if a live reference is already absent.
- The bot reports archive status on startup and in owner answer history when a message lacks a capture. Missing ANSWER_ARCHIVE_KEY is explicitly reported rather than silently skipping storage. Existing ciphertext is preserved on key mismatch. A successful new capture reports `Owner archive: initial version persisted` only after the database write completes. No message bodies or keys are printed in operational logs.
- In Railway, verify that ANSWER_ARCHIVE_KEY is set on the **bot service**, not only the database service, and keep the same existing key. If none was ever configured, generate one privately with Python: `python -c "import secrets,base64; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"`. Keep Message Content Intent on. Startup must report `Bot v3.9.3 ready` and `Owner archive status: Enabled`. Send a fresh own non-sensitive test message, edit it, then delete it. Check the owner question history and logs. No manual repair button, new variable or database reset.
- 318 local tests passed, including 6 new regressions covering recovery-before-create, duplicate events, encrypted SQLite persistence across edit/delete/restart, missing key, mismatched key, permissions and owner-only diagnostics. Discord gateway events are simulated; live Discord, Railway and PostgreSQL are not verified. The exact production cause cannot be confirmed without the service logs. Uncaptured prior text cannot be reconstructed. Existing authorization, retention and reset safeguards remain unchanged; no other participant's deleted/edited content is archived.

---

# v3.9.2 — Owner message history and status (historical)

- The existing encrypted self-history archive now applies to the configured owner's own newly captured text across all eight question categories and adult flags. Question labels do not establish whether individual messages are legally sensitive. Do not use this feature to collect protected health, financial, or other legally sensitive information. Discord Developer Policy §16: https://support-dev.discord.com/hc/en-us/articles/8563934450327-Discord-Developer-Policy. This is not a compliance certification. Existing consent, channel, owner-participant, viewing permission and encryption gates remain; no expansion to another participant's edited/deleted content.
- Owner Questions & Answers shows Available, Edited, Deleted, or Edited & Deleted. Edited entries show the latest text plus earlier versions in chronological order, with an existing History button for every retained full version. Deleted entries show the last captured text and earlier edits if present, with no dead link to the deleted message. Personal history shows current own messages only; deleted messages disappear from it. Long versions are abbreviated inline to fit Discord limits. The original plus up to 19 later versions are retained, for 30 days from first capture; the omitted count is shown when older middle revisions are discarded. The cap and expiration are unchanged. Attachments are not archived.
- New captures start on deployment; earlier versions that were never captured and already deleted messages cannot be recreated. Existing v3.9.1 automatic reference and log repairs continue. Reset, deletion requests and revocation still clear applicable archives. Keep the existing database, the same secret ANSWER_ARCHIVE_KEY, and Message Content Intent enabled. No new variables, commands or repair buttons.
- 312 local tests pass, including six new tests (one covers all eight categories and both adult flags through simulated gateway events), plus updated archive expectations. Real Discord, PostgreSQL and Railway are not verified. Use a newly sent own non-sensitive test message to confirm the four states after deployment.

---

# v3.9.1 — Automatic history and log repair (historical)

- Deploy over v3.9 using the existing database and variables. Startup reports `Bot v3.9.1 ready`. No new commands, buttons, or configuration. Keep Message Content Intent enabled and retain the same `ANSWER_ARCHIVE_KEY` if configured.
- A persisted, one-time migration rechecks previously scanned, authorized question windows without changing consent floors. A rate-limited worker automatically recovers missing message references from existing question windows in the configured question channel, resumes closed-window scans from persisted cursors, and periodically checks the active window. It does not require opening a menu. The existing v3.9 live preview renderer applies to both recovered and already indexed messages.
- Existing message references are checked after startup. Confirmed missing messages are removed from live answer history; eligible existing encrypted revisions retain their original archive behavior. Permission or transport failures do not count as deletions. A currently available edit may be reconciled into an already existing eligible archive; unknown intermediate edits cannot be reconstructed. No new retroactive content archive is created.
- Delivery audit records with a verified surviving post ID are corrected to use chronological posting numbers and explicit pool IDs. The worker attempts to update earlier bot-authored delivery logs in the currently configured private log channel only when a unique exact old body can be located in a bounded history lookup. Missing, ambiguous, modified, or inaccessible logs are not guessed at; historical events lacking the required details remain unchanged. Newly sent delivery logs use the corrected numbering.
- Recovery is bounded and incremental while the bot runs. Prior consent boundaries, resets, permissions, sharing, existing archive eligibility and retention remain unchanged. Messages deleted before being captured, old edit versions never captured, and content no longer available from Discord cannot be reconstructed. Existing open ephemeral panels may need to be reopened to display refreshed records.
- 306 local tests passed (296 existing + 10 new), Python compilation and ZIP integrity checked. Live Discord, PostgreSQL and Railway are not verified. Back up the database before updating; no reset needed.

---

# v3.9 — Category-independent live answer previews (historical)

- Removed the question-category and adult-flag check from live message display. Both `/menu` and `/owner` now show permitted current message text regardless of question category; harmless responses to intimate questions are no longer automatically hidden. The inline original-message link, status, author, timestamp, and existing 330-character preview limit remain. Attachments, unavailable messages, and another participant’s legacy direct-reply-only consent remain subject to the existing link-only behavior.
- This is a display change only. It does not extend data collection, sharing authorization, channel access, encrypted archive eligibility or retention, or edit/deletion history. Question adult flags still control age-restricted posting; they do not decide live preview visibility. The owner must not solicit or process protected health, financial, or other legally sensitive information through the bot, as described in Discord Developer Policy section 16. The application does not classify message sensitivity and this change is not a compliance certification. See https://support-dev.discord.com/hc/en-us/articles/8563934450327-Discord-Developer-Policy.
- Upgrade with the existing database and variables, including the same ANSWER_ARCHIVE_KEY if configured. Keep Message Content Intent enabled. Startup reports `Bot v3.9 ready`. No migration or question changes. All 296 local tests passed (291 prior tests with two intentionally updated expectations, plus five new tests covering both views across all categories/adult flags and unchanged access restrictions). Live Discord, PostgreSQL and Railway remain unverified.

---

# v3.8 — Chronological question history and reply display (historical; preview rule superseded by v3.9)

- Posted-question history in /menu and /owner is newest-first, with chronological posting numbers independent of the question-pool IDs. Existing records are numbered oldest to newest during database migration. The number persists across pages, filters, restarts and resets; removed posts can leave gaps and numbers are not reused. The original 365-question pool and existing question IDs are unchanged. Search by text, `#12` (exact posting number), `pool:148` (exact pool ID), or message ID. Plain numeric searches also retain legacy pool-ID matching.
- Both histories now have category filters in addition to their existing status filters. Owner history includes an archived-history filter. Choose one filter at a time; search works within it.
- Both reply detail screens show eligible live message text, an inline original-message link and the Available/Edited status, in addition to existing link buttons. A participant can now read their own authorized ordinary direct-reply text without channel tracking enabled. Other participants' legacy direct-reply-only records and adult/intimacy questions remain link-only; the reason is shown beside the clickable link. No change to archive eligibility, permissions or expiration. The original-message link is not shown for deleted archived messages.
- /menu → Privacy contains only the short owner-contact notice and navigation. Detailed retention disclosure remains in this documentation and /owner → Data Administration; the operator must provide that disclosure to participants before use. No change to consent or data request handling.
- Upgrade with the existing database, bot variables and ANSWER_ARCHIVE_KEY (if configured). Back up before upgrading. Keep Message Content Intent enabled. Startup reports `Bot v3.8 ready`. No new variables. No database reset required. 291 local tests passed (283 existing including one updated formatting expectation, plus 8 new). Python compilation and ZIP integrity checked. Simulated Discord and SQLite only; live Discord, PostgreSQL and Railway remain unverified.

---

# v3.7 — Encrypted owner self-history (historical)

This release optionally archives only the configured owner's own new text messages in the configured question channel during non-adult favorites, habits and experience questions. Ordinary answer tracking remains unchanged for both participants. No archive of another participant's edited/deleted messages, no attachments, no pre-deployment backfill, no intimate/relationship-sensitive question archive. Do not use archive-eligible questions to store legally sensitive information. The original and up to 19 further revisions are encrypted in the existing database; if more arrive, the original and most recent versions are retained, with an omitted count. Maximum 4,000 characters per version. Archive expiration is 30 days from first capture, not extended by edits or deletion. A question reset, owner data-clear request, channel change or tracking revocation removes relevant archives. Normal Discord deletion removes personal reply references but preserves eligible encrypted own-message history until expiration; the owner view includes a Deleted label and History button. A data deletion request is distinct from deleting an ordinary Discord message and must be honored, including backup handling. The owner is the only viewer, must also be a participant, and must have question-channel history permission. The privacy notice explains this. No hidden archive of the other participant.

**Railway setup:** Keep all existing variables and database. Generate a Fernet key privately using Python with cryptography installed: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Add the output as the secret Railway service variable `ANSWER_ARCHIVE_KEY`. Do not share the key, store it in source, or change it during redeployment: previously encrypted versions require the same key. Without a key, the archive is disabled and the normal answer system works. Keep Message Content Intent enabled. Back up securely and use one replica. Deploy v3.7. Startup reports `Bot v3.7 ready`. Test with a new own message during an eligible real question, edit it, then delete it. Open /owner → Questions & Answers → View answers → History; personal history should no longer show the deleted reply. Previously deleted/edited versions cannot be recovered. If the bot is offline, intermediate edits and deletions may be missed; an observed live version can be captured for an already archived message when reviewed. No permanent indefinite retention. Expiry is checked on reads and pruned periodically while running; operator must manage old backups and storage securely. See Discord Developer Terms section 5 and Developer Policy for data handling obligations.

283 local tests pass (272 existing plus 11 new). Encrypted SQLite restart and simulated Discord event/menu tests passed. Real Discord, PostgreSQL and Railway are not verified. Source package only, not deployed.

---

# v3.6 — Read-only Privacy notice (historical)

- Added a personal Privacy section with only a notice and navigation; removed contact text from the front page. Uses configured owner mention with notifications suppressed. Data Administration remains owner-only; no data behavior changes.
- 272 local tests pass (269 retained or updated plus 3 new); Python compilation passed. No new variables or schema changes. Actual Discord, real discord.py runtime and PostgreSQL remain unverified.

---

# v3.5 — Owner data administration and message status (historical)

- Removed registered /privacy command; normal personal menu now directs requests to the configured owner. Owner-only Data Administration supports participant selection, profile display and confirmed direct requests to enable shared/personal tracking or stop and clear records. Existing permissions and opt-outs remain; no automatic expansion of another participant's agreement. No new database schema or Railway variables.
- Added live Available/Edited status in both answer detail views. Deleted messages remain removed from both; no deleted-text archive. Existing question grouping, display names, IDs, timestamps and collection permissions retained.
- 269 local tests (259 retained/updated + 10 new; 4 obsolete slash-command tests retired). Syntax check passed. Questions unchanged. Actual Discord, real discord.py runtime, PostgreSQL and Railway still unverified. Deployment privacy notice and direct request handling remain operator responsibilities.

---

# v3.4 — Clean menu and reply presentation (historical)

- Removed the Data Controls and Set Up Answers navigation from personal menus. Registered separate `/privacy` action choices for information, explicit participant authorization and confirmed deletion. Existing consent safeguards retained. The former screen cannot be opened through normal navigation. No forced opt-in or permanent owner-only deleted-reply archive.
- Author display name and Discord ID, chronological timestamp, multiline previews, and direct-reply markers on personal and owner reply views; original message links remain available as buttons. User-provided names are escaped. Current limits: approximately 330 characters per message, three messages per page, link-only for adult/intimacy questions.
- 263 local tests passed (254 prior including updated UI/command expectations, plus 9 new regressions); syntax compilation passed. Question seed unchanged. No new variables or schema. No live Discord, PostgreSQL or Railway testing. Deployment-specific privacy notice/contact still needs operator setup.

---

# v3.3 — Automatic answer repair (historical)

- Fixed client configuration to request Message Content Intent. The previous client requested guild message events but not content. Added privileged intent startup error and safe operational logs for startup and committed answer references.
- Added one-time owner-participant defaults explicitly requested by the owner, persistent opt-out marker, scope repair and consolidated participant setup. No automatic permission expansion for the other participant. Four separate controls replaced with a single Data Controls screen retaining a deletion path. Removed old Enable Automatic Answers label; non-authorized users still have one-time setup.
- Existing automatic message grouping, recovery and current-window authorization boundaries remain. Ordinary messages in real question windows appear in personal and owner views; permitted text is fetched live. Save Reply remains removed. No new database variables; existing state migration adds an answer_profile map.
- 254 local tests passed: 243 prior (some navigation expectations updated), 11 new. Tests exercise actual constructor with a fake Discord base, tracking defaults, consent isolation, persisted opt-out, channel repair, actual message callback, answer recovery, both menus and simulated live text. Python compilation passed, question pool unchanged. No real Discord API or PostgreSQL/Railway testing; deploy and verify with the documented startup/message-indexing logs.

---

# v3.2 — Automatic answer recovery (historical)

- Removed Save Reply from real question/test layouts and personal question/collection shortcuts; preserved Save and Favorite. A legacy public button redirects to personal menu until refreshed.
- Added direct one-time consent flow in My Questions and empty answer screens, with private/shared choices and a direct Open Answered result button. Consent persists privately; no management consent event.
- Added bounded per-question recovery, persistent per-author cursors, current-window opt-in floor, permission/sharing checks, reset/pending safeguards, recovery status and ordinary-message callback regression tests. Existing live tracking remains automatic after enablement. Recovery is on demand when opening/reviewing/refreshing, not background historical import.
- 243 local tests passed (228 prior, adjusted where UI changed; 15 added). Python compilation passed; question seed/text unchanged. SQLite persistence tested. Live Discord, real discord.py, PostgreSQL and Railway deployment remain unverified. No new Railway variables.

---

# v3.1 — Channel answer history (historical)

- Explicit per-participant expanded channel tracking, with legacy direct-only consent retained. Core groups normal messages and replies by actual question boundaries, including replacement/manual posts, and prevents reassignment after reset. Metadata only; no content archives.
- Personal Answered list opens own messages directly. Owner review shows shared/authorized messages in time order, with short on-demand non-adult text previews and original links. Adult/intimacy and legacy direct-only answers are link-only. REST permission and content access require live verification. Gateway message content remains off; message cache disabled.
- Deleted message cleanup through raw events and on-demand NotFound verification. No historical backfill; missed deletions may leave list counts until checked. Existing open panels require refresh. Full deleted-content archive not implemented.
- 228 local tests passed (212 previous and 16 new); Python compilation passed. Question files unchanged. SQLite migration/persistence tested. Discord and PostgreSQL dependencies not installed locally; no live Discord, device, PostgreSQL or deployment tests performed. No Railway variable changes.

---

# v3.0 — Owner question and answer review (current)

- Added a direct owner home button, searchable posted-question list, visible-reply filters, participant-grouped reply links and pagination.
- Enforced owner/participant membership, channel view/history permissions and current reply tracking/sharing settings at each review.
- 212 local tests passed (203 previous, 9 new); Python syntax compilation passed. Discord API/device and PostgreSQL live tests remain pending. No schema changes or new variables.
- Review links point to original Discord messages; no automatic answer-text archival, relationship profiling or backfill. A link may be stale if a deletion occurred while offline.

# v2.9 — Quick collection actions (current)

- Direct public Save, Favorite and Save Reply buttons; private idempotent save confirmation and removal, with no public personal state.
- Direct per-result save/favorite/remove in personal question and collection lists; private reply picker retains the current list.
- Existing participant checks, channel visibility, sharing consent, owner-only cross-collection access, state lock and persistence retained. No changes to seed or schema.
- Local verification: 203 tests passed (192 prior tests with UI expectations updated, 11 new); syntax compilation passed. Live Discord and PostgreSQL testing pending. No deployment or new variables.

---

# v2.8 development status

| Feature | Status |
|---|---|
| Three-section personal menu | Implemented, simulated UI tested |
| Relevant button/title emojis and colors | Implemented, simulated UI tested |
| Formatted personal progress | Local tested |
| Full selected/all post history reset | Core tested |
| Persistent bot-only deletion queue, retries | SQLite and simulated deletion tested |
| Participant messages protected | Simulated author-guard tested |
| Existing consent and sharing controls | Retained in Answer Settings |
| Local tests | 192 passed (13 new; existing expectations updated for intentional behavior changes) |
| Question seed | 365, unchanged |
| New Railway variables | None |
| Live Discord / PostgreSQL | Pending |

Decisions: resets remove associated stored history and queue old bot posts for deletion, including previously recycled occurrences. Existing participant messages, management audits, settings and schedule timing remain; disabled/deleted questions stay unavailable. Full pool reset clears allocation counters when no posts remain, not elapsed days. Reset cleanup queue persists across restarts; deletion failures remain queued with backoff. No automatic deployment. discord.py and psycopg unavailable locally.

---

# v2.7 historical development status

| Feature | Status |
|---|---|
| Four-section personal menu and current-question shortcuts | Implemented; simulated UI tested |
| Direct question history filters and saved item grouping | Simulated UI tested |
| Reset one / selected / all posted questions | Implemented; core and simulated interaction tested |
| Preserve history, reply links, saved collections, skips, schedule and weights | Core tested |
| Search, page selection, cancel, explicit confirmation | Simulated UI tested |
| Existing recycle permission and reset log | Tested |
| Pending delivery and unresolved replacement protection | Tested |
| SQLite persistence | Tested |
| Tests | 179 passed (167 existing with navigation assertions updated; 12 new) |
| Python compilation | Passed |
| Question seed | 365, unchanged |
| New Railway variables or schema migration | None |
| Live Discord / mobile / desktop | Pending |
| PostgreSQL | Pending |
| Deployment | Not performed |

Decisions: reset does not erase history or alter the schedule, does not re-enable disabled/deleted questions, and does not override category weights. Resetting a resolved postponed question clears its hold. Reset All Posted snapshots eligible IDs at confirmation. Existing `recycle` grants are reused. Pending sends must be resolved before resetting; unresolved replacements are excluded. An exhausted schedule can be resumed separately. Actual Discord.py/psycopg libraries are unavailable locally; simulated checks do not establish real-device behavior.

---

# v2.5 historical development status

| Feature | Status |
|---|---|
| Explicit real mention test and explicit allowed mention targets | Implemented; mocked send tests passed |
| Role permission warnings | Core tested |
| Collection display name + Discord ID, REST fallback | Mocked UI tests passed |
| Start now / start later | Core and mocked action tests passed |
| Persisted immediate first day and no duplicate scheduled day | SQLite/core tested |
| Button colors and pink/blue menu titles | Local UI tests passed |
| Smaller permission-filtered task groups | All actions reachable in local tests |
| Existing questions and settings | Retained; exact legacy default title migrated |
| Tests | 163 passed (147 existing, 16 new) |
| Python compilation | Passed |
| Live Discord / mobile / desktop | Pending |
| PostgreSQL | Pending |
| Deployment | Not performed |

Known limitations: role pings need Discord channel/role permissions, and notification preferences can suppress notifications. Normal preview posts remain silent by design; explicit Test Saved Pings actually requests notifications. Missing display names are marked unavailable with the ID retained. Custom question titles and historical snapshots are unchanged. Older untracked tests retain previous buttons. No new environment variables or database schema change. No compatibility profiling of Discord data; existing consent rules retained.

---

# Current release: v2.4 question buttons and live votes
- Implemented: four distinct native Discord button styles, two-button rows in vote mode, persistent 0/2–2/2 vote label, removed Keep Question from active question layouts, same full layout in test posts, stripped Markdown heading prefix from embed titles only.
- Public message updates modify only components, never private panel text. Skip count derives from distinct configured participant IDs. Duplicate clicks, undo, legacy keep votes, queue/replacement state, restart persistence and failure retries covered locally. Replaced/queued questions disable vote/postpone; personal tools remain available. Stored posts are checked gradually after restart, newest first. Legacy Keep clicks refresh without voting. Untracked previews and historical message titles are not edited.
- Verified: 147/147 local tests (134 prior + 13 new), Python compilation, unchanged 365-question seed. Discord view/refresh tests use local doubles, not live Discord. No new variables or schema changes. Live Discord, PostgreSQL and real device rendering pending; no deployment performed.
- Privacy: visible aggregate vote counts can reveal participation in a two-person server by inference; named skip history still follows consent-based sharing, no reason stored, no automatic relationship profiling.

# Previous release: v2.3 appearance and activity logs
- Fixed hardcoded test embed by sharing the scheduled/manual/replacement question renderer. Plain text explicitly suppresses link previews. Full sample includes configured title, body, footer, color, visible mentions and mode-dependent button layout, with notifications suppressed and preview-only no-op callbacks. Test draft retains unsaved settings. No confirmation. No question or schedule mutation.
- Expanded appearance: ten preset colors, custom hex, hidden/custom title, question body template, optional footer, bold/normal text title, compact/spaced text, restore defaults. Backward-compatible settings migration and snapshot-aware recovery.
- Structured management audit: human-readable label, actor, date/time, previous/new settings and operation details; semantic-color log embeds with plain-text fallback; search and per-record view; explicit export. No-op saves suppressed. Scheduled/replacement deliveries logged; private skip/answer/collection permissions unchanged. Existing logs retain their original details, not invented history.
- Verified: 134/134 local tests, including 14 new cases, and Python syntax compilation. Question seed unchanged. Test send/action functions exercised with mocked Discord; actual Discord.py and PostgreSQL driver unavailable locally. Live integration and device rendering pending; no deployment performed. No new Railway variables.

# Current release: v2.2 interaction and attachment hotfix
- Implemented: acknowledge menu entry and skip/vote before waiting on per-user locks; retire old panels on explicit slash command; use deferred private webhook edits; perform database saves off the Discord event loop; add command, view and modal error reporting; clear attachments from every panel; use separate file-only private responses for explicit exports; confirm reply-link export; explain unknown answer status when tracking is off.
- Verified: 120/120 local tests (113 previous cases, updated entry assertions for the intentional reopen behavior, seven new regression checks). Python compilation passed. SQLite worker-thread save verified; question seed and scheduling algorithms unchanged.
- Pending: live Discord command, interaction and attachment testing; actual PostgreSQL driver behavior; Android, iOS and desktop. No deployment performed. Railway logs are needed to confirm the exact production timeout cause if it persists.
- No new variables, database schema migration, permissions or privacy changes. Backup existing database and redeploy one worker.

# Build status
- Implemented, core tested: revised 365-question seed; normalized duplicate prevention; balanced selection; scheduling date arithmetic and defaults; manual extra post logic; persistent SQLite state; reply-link consent/access model.
- Implemented, awaiting live verification: Discord menu, schedule service, notification and pending send recovery, PostgreSQL backend, management grants, channel checks, import/export, logs, direct reply metadata capture, deleted-link handling.
- Implemented, syntax checked only: separate voluntary compatibility HTML and text journal.
- Deliberately not implemented: collecting sensitive reply text, Discord message-text exports, automatic user/relationship profiling using Discord API data. No AI assessment of Discord answers.
- User tasks: create app and private adult channel, set variables, provision database, install/deploy, confirm permissions and privacy notice/contact, test live before enabling schedule.

## v1.1 preview
- Implemented and core tested: priority basic questions, 365-question count and balance, private per-person skip markers, undo/deletion/reply clearing, seed upgrade preserving used/custom questions. 28/28 core tests passed; Python compilation passed.
- Implemented, awaiting live verification: persistent Discord button and ephemeral undo, history display, PostgreSQL upgrade. New posts only.
- No change to compatibility or reply-text archival compliance boundaries.

## v1.2 preview
- Implemented: 37 revised prompts, including removal of three already-known topics; online and prospective long-distance relationship focus; early-priority coverage of readiness, communication and first meeting; versioned migration preserves historical snapshots and custom edits.
- Verified: 32/32 core tests, 365 normalized unique question texts, unchanged category counts, Python compilation. No new variables.
- Pending: live Discord, PostgreSQL, Railway integration. Private decline functionality and separate compatibility assessment remain unchanged.

## v1.3 preview
- Ten seed question text updates: five replacements, one exact requested edit and four additional wording revisions. All 365 seed questions are normalized-unique and preserve category balance.
- Versioned upgrade preserves custom edits and historical snapshots, retires previously posted rejected originals and applies wording-only edits to future posts.
- 35/35 core tests passed; Python compilation passed. Discord and PostgreSQL live integration remain unverified. No new environment variables.

## v1.4
- Implemented replacement on either participant skip, persistent queue, one replacement per post, category preference/fallback, and history linkage. Original remains visible; no scheduled day consumed.
- 42/42 local core tests passed and Python compilation passed. Live Discord/PostgreSQL integration remains pending.

## v1.5
- Three per-post skip modes (one, both, vote), reason-free uncomfortable button, optional explicit keep/skip voting, duplicate prevention, persistent vote state and searchable identity-aware action history. Named visibility requires participant membership, permission and the other participant's opt-in. General log channel receives anonymous activity notices. No question changes or new variables.
- 52 local core tests passed; Python compilation passed. Live Discord component/menu callbacks, permission behavior, and PostgreSQL remain unverified. No deployment performed.

## v1.6 update
| Feature | Status |
|---|---|
| Personal Remember and Favorites reference collections | Core tested; Discord menu pending live test |
| Owner-only opt-in cross-collection viewing | Core tested; Discord menu pending live test |
| Postpone with timed/manual release and replacement | Core tested; Discord button pending live test |
| Revisit history by response/skip/postpone status | Core tested; Discord menu pending live test |
| Adjustable weights and default equal weighting | Core tested |
| Personal progress and consent-gated both-answered count | Core progress tested; Discord aggregate pending live test |
| Migration and persistence | SQLite tested; PostgreSQL pending |
| Existing 365 questions and skip modes | Retained |

64 local core tests passed and Python compilation passed. No deployment or live Discord/PG test performed; packages unavailable locally. Remember uses references, not private answer text. No new variables. Owner access requires explicit saver opt-in, and reply sharing remains independent. Postpone bypasses skip votes as a separate explicit action and adds its button on new messages only.

## v1.7 mobile-first update
- Implemented: private mobile menu, persistent question shortcut, six-section navigation, search/paging/detail actions, native channel/user/role selectors, individual permission selection, settings presets/drafts, skip history participant filter, management log browser.
- Preserved: all original v1.6 core features, question seed, consent rules, existing storage, skip/postpone modes and schedule defaults. No new variables or schema migration.
- Verified: 64 existing core tests + 12 mobile navigation/layout tests using a Discord test double = 76 passing tests. Python compile passed.
- Limitations: no actual Discord client, Android/iOS rendering, PostgreSQL or Railway verification. Advanced bulk recycle and pending-send recovery still accept IDs; custom text, import files, initial deployment values and time zone may require keyboard entry. No bot deployment performed.

## v1.8 personal menu shortcut
- New daily posts use My Menu in place of My Question, retaining the persistent component ID. Private participant-only hub includes direct save/favorite actions, current-question tools, personal collections, status-filtered history and progress. /menu and existing privacy rules remain unchanged.
- 82 local tests passed (six new simulated navigation, access and isolation checks), Python compilation passed. No question, schema or variable changes. Actual Discord mobile and PostgreSQL testing remains pending. Older v1.7 buttons retain their label but route to the new hub.


## v1.9 single-panel update
- Implemented: per-user active private panel, in-place navigation/results/errors/exports, shared entry points for My Menu and /menu, skip/vote/postpone response reuse, modal stale-state protection, close and timeout cleanup, public-message edit guard.
- Verified: 82 prior local tests and 12 new simulated interaction tests (94 total); Python compilation passed. Question seed and core.py unchanged.
- Limitations: no discord.py or psycopg installed locally, no real mobile or database integration test; expired/dismissed/restart panels may need to reopen, and slash commands may show a transient acknowledgement. No new variables. No deployment performed.

## v2.0 owner/staff and personal menu separation
- Implemented: /owner guild command with optional question file; /menu personal only; My Menu opens personal scope even for owner; Home and results remain in their menu; management sections filter by feature grants; owner-only permissions and consent-shared collection lookup; stale panel and revoked-access guard; updated schedule-completion and skip-log pointers. Existing one-panel reuse, questions, database and variables preserved.
- Verified: 104 local tests passed (94 prior cases retained, two expectations updated for intentional interface changes, ten new menu separation checks). Python compilation passed.
- Pending: actual Discord command sync, Android/iOS interactions, role permissions and PostgreSQL. No deployment performed.

## v2.1 button-first update
- Implemented: named action buttons across all seven menu sections, overflow navigation, direct personal home shortcuts, numbered question-opening buttons, button filters, skip and postpone choices, category and balance controls, appearance and timing presets, channel-type buttons. Native Discord object selectors and permission multi-select are retained.
- Verified: 113/113 local tests (nine additional tests; previous interface assertions updated to match buttons), Python compilation passed. The v2.0 core.py and questions.json hashes are unchanged.
- No new variables, schema migrations or question changes. Personal and owner access boundaries and single-active-panel behavior retained.
- Pending: actual discord.py and PostgreSQL integration, Discord desktop, Android and iOS rendering and deployment. Tests use a Discord test double; no live deployment was performed.

## v2.6: theme scope correction
- Removed decorative hearts from routine menu labels, section headings, modal titles and the secondary dashboard heading. Retained the two home titles, My Menu shortcut and default question title. No changes to question data, permissions, persistence, or scheduling. Custom question titles are not overwritten.
- 167 local tests passed (163 existing, with UI label expectations updated, and four new regression tests). Python syntax compilation passed. Real Discord rendering and PostgreSQL remain unverified. No deployment performed and no new variables.
