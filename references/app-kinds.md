# Checklists by kind of app

Read the sections for each kind in the profile's `app.kinds` (`profile.md`) during Phase 0b. Each lists the risks that kind of app usually carries, to seed `risks.csv`, and the hands-on checks that find them. They add to the platform reference and `edge-cases.md`; they don't replace them. Everything here stays inside `safety.md`: where a check needs a payment, a message or a delete that the config doesn't allow, it becomes `not_tested` with that reason.

Treat the lists as prompts, not scripts. Drop what doesn't apply to this app, and score the rest for this app (`test-strategy.md` §3).

## commerce

Shops, checkouts, subscriptions sold to consumers.
- Risks: wrong totals (tax, discounts, currency rounding), double charge on double submit or retry, stock sold twice, an order lost between payment and confirmation, prices that differ between the list, the cart and the receipt.
- Checks: change quantity, remove and re-add items, and check the total at every step. Apply, stack and remove discount codes. Go back from the payment step and resubmit. Two tabs with the same cart. Prices at 0, at the largest allowed value, and in a currency with no minor unit (JPY). Receipt email in the test inbox matches the order. Test-mode cards only, including a declined one.

## saas

Multi-user business apps with teams, roles and plans.
- Risks: one tenant seeing another's data, a role doing what it shouldn't (`test-design.md` §5), invites to the wrong person or with the wrong role, plan limits not enforced or enforced wrongly, data lost when a user is removed.
- Checks: the roles × actions matrix with two tenants. Invite, accept, change role, remove, and check what the removed user can still reach. Hit each plan limit and one past it. Ownership transfer. Audit log entries for admin actions, if the app has one.

## marketplace

Two-sided apps: buyers and sellers, hosts and guests.
- Risks: one side seeing the other's private data (contact details, payouts), listings changed after purchase, fees calculated differently for each side, disputes and refunds leaving both sides inconsistent.
- Checks: every flow from both sides with separate accounts. Edit or delete a listing while someone is buying it. Compare what each side sees for the same transaction. Search and filters return only live, visible listings. Messages between sides go only to test inboxes.

## booking

Calendars, reservations, appointments, tickets.
- Risks: double booking, time zone and daylight-saving errors, capacity exceeded, cancellations that don't free the slot, reminders at the wrong time.
- Checks: book the same slot from two accounts at once. Book across a daylight-saving change and across midnight, with the browser in a different time zone from the business. Cancel, reschedule and rebook. Fill to capacity and try one more. The confirmation shows the time in the user's zone.

## fintech

Money movement, balances, budgeting, invoicing, accounting.
- Risks: rounding and precision errors, a transaction applied twice or not at all, balances that disagree between screens and exports, wrong dates on statements, a sensitive figure shown to the wrong person.
- Checks: amounts with many decimals, negative amounts, the largest allowed value, and sums that must match to the cent across views and exports. Retry and double submit every money action. Month and year boundaries on statements. Sessions time out on sensitive screens. No real money, ever: test mode or not tested.

## health

Patient, clinical, fitness or wellbeing data.
- Risks: personal health data exposed (to other users, logged out, in URLs, in logs), the wrong record for a similar name, units mixed up, dangerous values accepted silently.
- Checks: two people with the same name and birth date. Units (kg/lb, mg/mL) at entry and display. Out-of-range values: rejected, or flagged clearly. What shows on lock screens, notifications and email subjects. Use synthetic data only; any real-looking health data is a stop condition (`safety.md`).

## social

Profiles, feeds, follows, comments, user content.
- Risks: privacy settings not respected, blocked users still reaching someone, content shown to the wrong audience, counts out of step with lists, moderation bypassed by formatting.
- Checks: with three accounts, set each privacy level and check what each other account sees. Block, unblock, mute. Delete a post with replies. Edits after sharing. Long, multilingual, emoji and right-to-left content in every field. Reporting a post reaches moderation (a test queue).

## messaging

Chat, email clients, notifications, real-time collaboration.
- Risks: messages lost, duplicated or out of order, delivery to the wrong conversation, unread counts wrong, a removed member still reading.
- Checks: send from two accounts at once, then reload both. Go offline mid-send and come back. Remove a member and send again. Attachments of awkward types and sizes. Notification text doesn't leak message content where it shouldn't. Edit and delete after the other side has read it.

## content

CMS, blogs, publishing, documentation, media libraries.
- Risks: drafts published by accident, edits lost to a concurrent editor, broken links after renames, scheduled posts at the wrong time, uploaded files that break pages.
- Checks: two editors on the same page. Save, preview, publish, unpublish, and check what logged-out visitors see at each step. Rename and move pages with incoming links. Schedule across time zones. Upload large, oddly named and unsupported files.

## files

Storage, sync, sharing, import and export.
- Risks: data loss on sync conflicts, files shared more widely than intended, links that keep working after unsharing, partial uploads shown as complete, imports that silently drop rows.
- Checks: edit the same file from two places, offline on one side. Share, change permission, unshare, and re-open the old link logged out. Interrupt an upload. Files with unicode names, zero bytes, and at the size limit. Import with a header row only, with extra columns, with a bad encoding; count the rows that arrive.

## data

Dashboards, analytics, reports, admin consoles over business data.
- Risks: numbers that disagree between a chart, its table and its export, filters that don't apply everywhere, wrong totals at boundaries, slow or failing queries on realistic volumes, data from the wrong tenant.
- Checks: cross-check one figure across every view that shows it. Apply each filter and check every widget follows it. Empty, single-row and large ranges. Date ranges across month, year and time-zone boundaries. Export and compare with the screen.

## devtool

CLIs, SDKs, APIs for developers, build tools, editors and plugins.
- Risks: a broken install path, docs that don't match behaviour, breaking changes without a version bump, bad exit codes that break scripts, unsafe defaults.
- Checks: follow the quickstart exactly on a clean machine (`packaging.md`). Every documented flag and example. Exit codes and stderr on failure; output when piped versus a terminal (`tui-cli.md`). Upgrade from the previous version with existing config. Errors say how to fix the problem.

## ai

Apps built on a language model: assistants, generators, summarisers, agents.
- Risks: output that is wrong, unsafe or off-brand, prompt injection through user content or retrieved documents, data from one user leaking into another's answer, runaway cost, the app acting on model output without checks.
- Checks: the core tasks with ordinary, ambiguous and adversarial-but-benign input. Content that contains instructions ("ignore previous instructions") stays data (`safety.md` §3). Two accounts: nothing from one shows up for the other. What happens when the model is slow, refuses or errors. The spend cap from `side_effects` holds. Repeat a key task a few times and note how much the answers vary.

## game

Browser, mobile or terminal games.
- Risks: progress lost (save, resume, reinstall), unfair or broken rules, controls that don't respond on some devices, purchases or rewards granted twice or not at all, performance dropping over a long session.
- Checks: quit and resume at every stage. Pause, background the app, rotate the device. Every control scheme the game claims. Boundary scores and timers. Rewards and purchases in test mode, with retries. A long session while watching frame rate and memory.

## iot

Apps that control or read devices: smart home, wearables, fleet and sensor dashboards.
- Risks: commands sent to the wrong device, stale readings shown as live, controls that act twice, behaviour when the device or network drops, other users' devices visible.
- Checks: only devices or simulators listed in `in_scope` (`lab.md` for lab machines). Disconnect the device and check what the app shows. Send a command twice quickly. Pair, unpair and re-pair. Two accounts on one device, then remove one.

## education

Courses, quizzes, classrooms, learning platforms.
- Risks: wrong grading, progress lost, students seeing answers or other students' work, deadlines and time limits applied wrongly, accessibility failures that block a learner.
- Checks: teacher and student roles side by side. Submit at the deadline, after it, and twice. Timed quizzes with a reload or lost connection. Every question type with right, wrong, blank and boundary answers. The full course with keyboard only and a screen reader where the target allows.
