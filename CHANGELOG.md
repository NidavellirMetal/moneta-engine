# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.5.0] - 2026-12-29

### Added

- `pays_joint` marks the member who pays the joint bills. At most one member has it, and giving it to another member moves it.

### Fixed

- The settlement took the two adults in the order of their random ids. When the wrong one came first, the figure was that of the other adult. It now uses `pays_joint`, and it is null while nobody has the mark. **After the update, set the mark once.**
- The joint share of each month was rounded down, so the settlement lost half a cent in every odd month. The rest now goes to the next month, and a period adds up to the exact share.
- The monthly update of the Python packages works again. Dependabot proposed releases that `uv` still holds back. It now also leaves out `ruff`, which follows the pinned `python-quality`.

### Changed

- The updates of December: `starlette` 1.11.2, `python-multipart` 0.0.37, and `google-re2` 1.1.20261208.

## [0.4.0] - 2026-12-28

### Added

- `GET /api/v1/reports/beneficiaries` lists what was spent on each member of the household in a period, the largest first.
- The refusal of `:revert` names the lines that a person changed after the confirmation: `edited_count`, and the first fifty in `edited_lines`.

### Changed

- **The license is proprietary.** Releases up to 0.3.2 stay under the MIT License.
- The repository and the image belong to Nidavellir Metal: `ghcr.io/nidavellirmetal/moneta-engine`. The images up to 0.3.2 stay at the old address.
- Python 3.15 and later are outside the supported range. A dependency has no solution there, and the monthly update stopped for that reason.

## [0.3.2] - 2026-12-28

### Changed

- The migration of the old workbook keeps a row whose day does not exist in its month, such as 31-11. It takes the last day of that month, and the report lists the row under `moved_date`. Such a row was left out.

## [0.3.1] - 2026-12-28

### Fixed

- A rule run that wrote lines keeps its undo. A second acceptance after a rule changed marked the run as out of date, and `:revert` was then refused for good.
- The bank debit of one card no longer takes the open statement of another card that has no debit name yet. Equal amounts are matched before different ones.
- The model is trained again after a merchant alias changed the names of registered lines. Every retrain took the lines for unchanged.
- A card keeps the name of its bank debit when a merchant alias renames that debit. Later statements stayed without their debit.
- A second card of the same issuer gets a cashback programme of its own, so its cashback is in the report of the card. The dashboard adds every card of the issuer.
- The CSV export for Excel in Portuguese begins with a byte order mark. Excel showed every accent as two wrong characters.
- A rule run goes on when an import is reverted while it is written. The run stopped as `failed`.

### Security

- `SECURITY.md` links the form for a private report.

## [0.3.0] - 2026-12-28

### Added

- `GET /api/v1/transactions` takes `batch_id`, the lines that one import registered.
- A `generic_csv` profile can group the thousands with a comma, as in `1,234.50`. Two equal separators are `422 invalid_body`.

### Fixed

- A waiting line that a person edited, or put aside, follows a subcategory that is merged or renamed and a tag that is renamed. It kept the old name, and its confirmation was refused as `invalid_body`.
- An import of a CSV holds its period: the first and the last day of its lines.
- A scope or category set by `POST /api/v1/transactions:bulk-update` is marked `manual`, so a rule run leaves the line alone unless `include_manual` is set. A tag changes no origin.
- `seed-demo` stores the purchases of a card statement as a negative sum, as the PDF parser does. The settled demo statements showed a difference of twice their debit.

## [0.2.0] - 2026-12-27

### Added

- The OpenAPI document declares the answers of the upload, import, inbox, job, model, reclassify, tag, merchant-alias, import-profile, and legacy-label routes, and the multipart form of `POST /api/v1/imports`. The JSON is the same.
- A staged row holds its stored `explanation`: the deciding step, the rule and its name, the history count and share, and the model's best three.
- An import, in the history and on its own, holds its `balance` check, the confidence `bands` of its pending rows, and `refresh_pending`. `GET /api/v1/staging/summary` holds the bands and the waiting refresh, for each batch and over all.
- `POST /api/v1/imports` takes `profile_id`, a saved `generic_csv` profile, to read a CSV with other columns. An unknown profile is `404 not_found`, and a file it does not fit is `422 profile_mismatch`.
- A rule counts the confirmations that kept its proposal and those where a person changed it, and a later change of the labels or amounts of its line. Notes and tags count as neither. A reverted import takes its counts back.
- The `high_override` finding names the three corrections that people made most often.
- Two equal corrections of a merchant and sign open a rule suggestion, unless an active rule already gives that label or the pair is dismissed or snoozed.
- A card statement with nothing to debit reads as reconciled and takes no debit.
- `GET /api/v1/statements` and `/statements/{id}` list card statements with their totals, what is registered and what still waits, the debit, and a status.
- `PUT` and `DELETE /api/v1/statements/{id}/settlement` set and remove the debit of a statement by hand. A removed debit is not linked again by itself.
- `GET /api/v1/cashback/programs`, `PATCH /api/v1/cashback/programs/{id}`, and `GET /api/v1/cashback/entries`. A card has one programme.
- A `recompute_links` job runs after a confirmation and after a card file. It settles a statement whose debit was confirmed or migrated earlier, and writes a fee or refund link that two confirmations at the same moment left out. It changes no link that exists and restores none that a person removed.
- A row of `GET /api/v1/transactions` holds its description, its parts, whether it is linked, and who confirmed it. A part names its beneficiary. The list states the `count` and `total_minor` of everything the filters match.
- `POST /api/v1/transactions:bulk-update` takes `add_tags`, which keeps the tags a part already has. It is refused together with `tags`.
- The image runs `worker`, `worker --check`, `db upgrade`, `db check`, `user create`, `user disable`, `user reset-password`, `migrate-legacy`, and `parity-report`. The README lists their exit codes. A password is read from standard input.
- `seed-demo --synthetic NAME` fills an empty database with an invented household: a year of confirmed lines, card statements, one rule, and a month that waits in the inbox. It refuses a database that holds anything.
- `legacy-check WORKBOOK` counts what a legacy workbook holds and compares its monthly columns with what the rows add up to. It needs no database and prints no description or amount.
- `migrate-legacy` takes `--child CATEGORY` for each child's category, and `--show-names`.
- `compose.yaml` starts the database, one upgrade run, the API, and the worker. `scripts/smoke-compose.sh` runs every command against a built image.
- The joint report lists every active category in the order of the taxonomy, what the partner brought in and owes for each period, and the settlement of the two adults. A year has the fixed and discretionary rates against the reference income.
- The member report lists the categories the adult spent alone and the investments. A year has the fixed, discretionary, and investment rates.
- `GET` and `PUT /api/v1/settings/reference-income` hold the income that the yearly rates compare with. `GET`, `POST`, and `DELETE /api/v1/settings/settlement-adjustments` hold what one adult owes the other outside the ledger. A payment stays a transfer line.
- `GET /api/v1/categories/{id}/subcategories` lists the details of a category.
- `GET` and `PUT /api/v1/settings/saved-views` keep names for the filters of a list, for each user.
- `POST /api/v1/transactions` takes `allow_duplicate`, so two equal cash purchases on one day can both be registered.
- `GET /api/v1/users` lists the sign-in users by id and display name, and `GET /api/v1/scopes/{id}/shares` lists the shares of a scope.
- An account answers its `identifier_last4`, `closed_on`, and `settlement_merchant_key`.
- `PUT` and `DELETE /api/v1/import-profiles/{id}` replace and delete a saved mapping. The imports that used it stay.
- An edit of a staged purchase relabels its conversion fee at once and answers it in `followed`. A fee that a person edited keeps its labels.
- A new rule takes `suggestion_id`. Saving it accepts the suggestion and links it to the rule.

### Changed

- The options of a `generic_csv` import profile are the column mapping the parser reads; other options are `422 invalid_body`. A profile that 0.1.0 saved does not work: create it again.
- `GET /api/v1/imports` takes the opaque cursor of the other lists. A batch id as a cursor, or a cursor of another account filter, is `422 invalid_cursor`.
- A second equal cash line answers `duplicate_line` instead of `conflict`.
- The preview of the whole ruleset runs the rules and the history, not the model, which only the worker holds.
- `GET /api/v1/transactions` and `GET /api/v1/staging/rows` list the newest value date first; a staged row without one comes before the dated rows. Their cursors, and the cursor of `POST /api/v1/rules:test`, are opaque and tied to the filters: an older cursor, an edited one, or one of another request is `422 invalid_cursor`.
- `migrate-legacy` prints how many names blocked a run, and the names only with `--show-names`.
- The migration reads the database once and writes in batches, so a workbook of 11,000 rows is registered in seconds. Cash and card rows keep the scope and the label of their sheet.
- `parity-report` adds cash and card rows to the totals of their scope.
- The OpenAPI document declares the answers of the sign-in, probe, member, scope, account, and report routes, and the problem body with its list of codes. The answers are unchanged.
- `POST /api/v1/rule-suggestions/{id}:accept` only returns the draft of the rule. The suggestion stays open until a rule is saved with its `suggestion_id`.
- The OpenAPI document declares the query parameters of the rule, rule finding, rule suggestion, and rule run lists. A page size that is no number is `422 invalid_body` there, instead of ignored.
- **Breaking:** `MONETA_TRUSTED_PROXY` is removed and startup refuses it. Set `MONETA_TRUSTED_PROXIES` to the addresses of the proxies. A bind outside the loopback needs that list and secure cookies.
- With `MONETA_COOKIE_SECURE=false` the cookies are `moneta_session` and `moneta_csrf`, because a browser drops a `__Host-` cookie that is not Secure.
- A file is parsed off the event loop, so other requests are answered meanwhile. One process takes four uploads and runs two parsers. Beyond that the answer is 503 `busy` with `Retry-After`.
- A parser process that cannot start answers 503 `parser_unavailable`.
- A file that was already imported is answered with 409 before it is parsed.
- A sign-in lock applies to one name from one address, so failures from elsewhere do not lock the owner out. Unknown names lock too. A failure is forgotten after 24 hours, and a 429 carries `Retry-After`.
- At most two passwords are hashed at once. When eight requests already hash or wait, sign-in and password change answer 503 `busy`.
- A session records when it was last used at most once in five minutes.
- A request body over 1 MiB is refused with 413, also when it declares no length. An imported rule file may be 4 MiB and a statement 10 MiB.
- The service no longer serves `/docs`, `/redoc`, or `/openapi.json`. The committed `openapi.json` describes the API.
- uvicorn writes no access log, because a search puts statement text in the query string. It no longer rewrites the client address from forwarded headers.
- A statement of more than 10 000 lines is refused with `too_large`.
- The image is built from Wolfi packages. It has no shell and no package manager, and the application files are read-only for the runtime user.
- A conversion fee, its stamp duty, and a refund copy the split of their purchase when both are in one file.
- A refund that found no purchase is proposed from the purchases of its merchant, and its confidence stays under the high band.
- The database has four new revisions. They add the columns of the pipeline and the worker, and the indexes of the lists, the history, and the inbox. A reverted file no longer holds its hash in the database. Run `moneta db upgrade` before the new application. A downgrade keeps every batch, and changes the stored hash of the extra batches of one file.
- `DATABASE_URL` has no default. A command that needs it and does not get it stops with status 3.
- `serve` and `worker` do not start on a database that is not at head.
- A worker claim is committed before the job runs, has a token, and lasts two minutes while it is renewed. A result is written only while the claim is still held. A lost database is tried again three times; any other failure makes the job dead at once.
- The worker logs one JSON line for each event, with the job id, its kind, a fixed code, and the class name of the error.
- A request for a job that already waits joins it, and keeps it from running until the request is committed.
- The nightly work runs once for each day at the first poll after 03:00 UTC. It deletes sessions a day after they end, done jobs after 30 days, dead jobs after 180, and previews after 180, and it counts the recent hits of each rule.
- A long apply commits every 500 lines.
- The model version includes the labels and amounts, so a line that is edited in place trains another model.
- `moneta_classify`: `LinkContext.settlement_merchant` is now `settlement_merchants`, and it takes registered `candidates`. `propose_settlements` takes a set of merchant keys. A proposal names the other end of its link.
- **Breaking:** confirming one row of a confirmation group also names every other pending member in `members`, as `row_id` and `proposal_hash`, or is refused with `group_incomplete`. A skip names every member in `row_ids`. A `proposal_changed` problem says which `row_id` changed.
- A registered line keeps the rule or model version that proposed it, and the foreign amount, currency, and rate. A batch records when it was finished.
- A revert returns `unlinked_count` and `reopened_count`. A row of another file that was skipped as a duplicate of a removed line returns to the inbox, unless a person decided the skip.
- An import and a refresh build their proposals from the same input: confirmed history, split templates, the kind of the account, registered purchases, unsettled card statements, the debit names of card accounts, merchant aliases, and the high-confidence line of the active model. An import also queues a refresh of its batch.
- **Breaking:** a purchase and its conversion fees in one file form a confirmation group, so `group_id` is now set and a confirmation names every member.
- A proposal names the other end of a link in `link`, which the hash does not cover.
- A history or model proposal that names the personal scope of a member who does not own the default scope of the account is never in the high band.
- A file is staged with a fixed number of database statements, and its rows are inserted together.
- An alias pattern written as a regular expression runs in RE2. Backreferences and lookarounds no longer match.
- An alias change also renames the merchant of pending rows, and queues their batches.
- A card file stores its statement once for each account and period, and a confirmed line names it. Another open batch is refreshed, so a debit that already waits finds it.
- Confirming a card line records the cashback printed for it. A purchase that already has a migrated cashback entry gets no second one.
- A card line that the workbook migration registered is skipped as a duplicate, once, when the amount is equal and the day is at most three days away. A person can reopen it.
- Confirming writes the fee and refund links that were proposed, whichever end is confirmed first.
- A direct debit of exactly a due statement's amount is proposed as its settlement while the card has no debit name. Confirming it settles the statement and gives the card that name.
- A merchant that was split in 30% of its confirmed lines is proposed with one label and `needs_split_hint`.
- **Breaking:** a file whose account number belongs to another account, or a card statement chosen for an account that is not a credit card, is refused with 409 `account_mismatch`. The first confirmed line of a bank file gives its account the number, kept as a keyed hash and its last four characters.
- `POST /api/v1/imports/{id}:reclassify` queues the refresh for the worker. `updated` counts the rows that will be recomputed, and `job_id` names the job, or is null when there is nothing to do.
- A refresh in the worker scores with the fitted model. The explanation of each proposal is stored on the row: the step, the band, the rule, the history count and share, and the three leading scopes and categories of the model. It holds no statement text.
- `GET /api/v1/transactions/{id}/explain` answers with what was stored for the line. A rule saved later is still named in `rule`, and does not change `step`. A line with nothing stored is read from rules and from 24 months of history.
- A retrain reads the newest 50,000 lines. When another model version becomes active, every open batch is refreshed.

### Fixed

- An upload that names a saved profile of another account is refused as `422 profile_mismatch`. It was read with that mapping.
- The running-balance check of a file that lists the newest line first flagged every line.
- Past 50 000 lines the rule diagnostics and suggestions read the oldest lines and left out recent ones. They read the newest.
- A tag with a space, an accent, or a capital could be created and then never used. Parts, rules, and bulk edits take a tag by its name, whatever its case.
- A new code for a subcategory, and a new name for a tag, left rules and split templates with the old one. A merge of subcategories left the split templates. All of them follow now, and the waiting rows are proposed again.
- The member report applied the joint share of the last day to every month. Each month now uses the share in force at its end, as the settlement does.
- The rule test read the lines in random order, so past 50 000 lines it could leave out recent ones. It reads the newest first.
- Two uploads at the same time could leave the same line pending twice, or answer 500 for two copies of one file.
- A file name with accented letters or a semicolon was stored damaged.
- A NUL character in a text field returned 500. It returns 422 `invalid_body`.
- A sign-out while another request of the same session ran could answer 500.
- Every upload to the published image failed with 500. The parser process runs the entry script again, and that started a second server.
- The bank export could not be imported: a line with no foreign amount holds dashes, which were read as a bad amount.
- Card statements could not be imported. The reader now follows the layout of the real statement: it takes the sign of each amount from the running balance, and refuses a file whose debt or cashback total does not match its rows.
- The legacy workbook gave no row: the reader now follows the sheets and columns of the real workbook, and a sheet that is present but gives no row is an error.
- The cashback of the old workbook is read as each programme writes it, and links to its purchase. Refunds in the cash and card sheets are kept, and a card line counts in the month of its value date.
- A statement whose parsed result is larger than 64 KiB, about 300 lines, was reported as a timeout.
- A ledger of about ten thousand lines never got a model. The fit took 28 minutes and the worker drops a job after 15. Another solver takes less than a minute, and the image no longer starts one thread for each processor of the host.
- A model whose test lines miss the precision target of 0.97 could still mark a proposal as high confidence. Its proposals now stop at medium.
- The model page showed that history answered no line. The share is now measured on the lines that the test period holds.
- A rule run that was accepted could overwrite a line that a person changed while the write was still waiting. It leaves that line alone and reports it as `skipped_modified`.
- A rule run, and its undo, dropped the tags, the notes, and the beneficiaries of a line. They stay.
- A conversion fee follows its purchase when the purchase is edited, changed in bulk, or changed by a rule run, and a split purchase splits the fee. A fee that a person labelled apart stays as it is.
- The preview of a rule changed lines that the rule does not match, and it put a line without a named scope in the joint scope. Only the rule decides now, and the line keeps its scope.
- The preview of a rule with a split template changed nothing. A split inside one scope no longer counts as a scope change.
- The list of scope changes of a preview could end before the last one.
- A rule run that failed half way could not be undone.
- `PATCH /api/v1/accounts/{id}` needed every field and could not close an account. A field that is left out stays as it is.
- The search of the transactions and of the inbox missed a word typed with other accents.
- `possible_duplicate=false` was ignored in the inbox.
- A rule suggestion stayed open after a rule or new lines had answered it. The next pass removes it, and a snoozed one stays.
- A merchant alias, saved or imported, could hold a pattern that never matches, such as one with a lookahead. It is `422 invalid_regex`.
- An apply whose job is dead no longer leaves its preview `applying`. The preview is `failed` and can be accepted again.
- A worker that is killed no longer retries the same job for ever, and one failed job no longer stops it or leaves a partial write.
- A command that was started without `DATABASE_URL` no longer uses a local database.
- The nightly work is no longer queued at every poll of 03:00, or missed when the worker is busy then.
- A model that cannot be fitted is no longer fitted again at every poll.
- A refund no longer has zero parts at full confidence.
- A refresh no longer removes the `possible_duplicate_of` warning of a row.
- `:reclassify` no longer replaces model proposals with the account default.
- In a file of several years, an early refund no longer loses its purchase to newer purchases of the same merchant.
- A worker without the active model no longer replaces model proposals with the account default.
- In a file of several years, an early conversion fee no longer loses its purchase.
- A refresh no longer fails for an account without a default scope. A part that only the default would place has a null `scope_code`, the proposal says `unresolved: scope_required`, and a confirmation is refused until a scope is chosen.
- A rule on the account kind, or on the original currency, now gives the same proposal at import and at refresh.
- A proposal is no longer stamped with a ruleset version newer than the rules it was made with.
- A split template with fixed parts larger than a small line no longer fails the whole import.
- A line no longer counts in its own history.
- A database password with `%` no longer breaks the migrations.
- An older model run can become the active one again.
- A revert without `force` no longer refuses a line that nobody edited.
- A revert no longer fails when a duplicate, a rule, a preview, or a statement points at its lines.
- A reverted file can be imported again.
- A duplicate that a person reopens can be confirmed, and two equal withdrawals can both be registered.
- A revert frees the workbook rows that its lines had claimed.
- Two requests can no longer both act on one inbox row, and a background refresh no longer writes over an edit, a confirm, or a revert.

### Security

- A forwarded client address counts only from a listed proxy, read from the right. Before, a client behind the proxy setting could name any address.
- An unknown and a known name get the same sign-in answers in the same order. Before, only a known name could be locked, which told a stranger that it existed.
- A wrong current password counts against the sign-in limits, so a stolen session cannot guess the password without limit.
- A password change and the end of every session are one transaction, and a sign-in that overlaps it leaves no session.
- A stored password hash with old parameters is replaced at sign-in.
- `PATCH /api/v1/rules/{id}` checks the session before the `If-Match` header.
- Every response has a content security policy, a referrer policy, a resource policy, and, with secure cookies, `Strict-Transport-Security`.
- An unexpected error answers 500 `internal_error`. The log has its type and the route, never its message. Database errors leave out their parameters.
- A text cell of the CSV export that a spreadsheet would run as a formula starts with an apostrophe. Amounts and dates are unchanged.
- The parser process writes nothing to the log, so a library message cannot quote the file. It also writes no core dump.
- The image scan needs no waiver. The packages behind eleven expired waivers are gone.
- `pillow` and `pypdfium2` are no longer installed. The engine did not use them.

## [0.1.0] - 2026-12-11

### Added

- Ledger HTTP API. An imported line stays staged until a person confirms it.
- Container image on GHCR. A `v*` tag publishes it. The process listens on port 8080 and does not register a line.
- OpenAPI document attached to the GitHub Release.
