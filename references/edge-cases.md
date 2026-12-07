# Edge-case catalogue (all platforms)

Contents: data-type probes · numbers · dates and time · files · CRUD and follow the data · state · concurrency and interruptions · locale

Based on Elisabeth Hendrickson's Test Heuristics Cheat Sheet (data-type attacks, Goldilocks: too big / too small / just right, CRUD, follow the data) and common QA practice. Choose values with partitions and boundaries (`test-design.md` §1) rather than at random, and record one coverage row per partition, not per value. Apply each probe to every input that accepts it, as far as the depth allows. For each probe, check four things: what the app accepts, what it shows back, what it stores (reload and look again), and what happens everywhere else that value appears.

## Text input probes

| Probe | Value(s) |
|---|---|
| Empty / whitespace | `""`, `" "`, a value with leading and trailing spaces, a tab |
| Length (Goldilocks) | 1 character; the documented max; max+1; 255 / 256; 1,000; 5,000+ for text areas |
| Real-world names | `O'Brien`, `José Ñúñez`, `李雷`, `Nguyễn`, `X Æ A-12`, a name with a hyphen and a space |
| Unicode | emoji `🚀👩🏽‍💻`, combining characters `é` written as e + ◌́, right-to-left `مرحبا`, zero-width space |
| Display / escaping (benign) | `<b>bold</b>`, `"double" 'single'`, `&amp;`, `\n` as literal text, `{{name}}`, `%s` |
| Paste | paste text with trailing newline / formatting, paste into fields that block paste |
| Duplicates | the same name or email as an existing record, differing only in case or trailing space |

The display probes check that text is shown exactly as typed, everywhere it appears later. They are not exploits. Don't escalate to scripts or query payloads (see `safety.md`).

## Numbers

0, 1, −1, the documented min/max and one beyond each, 2^15±1, 2^31±1, decimals where integers are expected (and the reverse), very large values (`1e309`), leading zeros, `1,000.50` and `1.000,50`, a currency symbol typed in, text in a number field, and negative quantities or prices.

## Dates and time

29 February, 31 December → 1 January, the days the clocks change (daylight saving), far past and far future, empty, a different timezone in the browser or device than on the server, relative words ("today", "yesterday") around midnight, and date formats in different locales.

## Files (uploads and imports)

Empty file, very large file (just over the stated limit), wrong extension, right extension with the wrong content, a file name with spaces, unicode or 255 characters, uploading the same file twice, cancelling an upload halfway, and an image with unusual dimensions or EXIF rotation.

## CRUD and "follow the data"

For each main object (project, order, message…):

1. **Create** it. Does it appear in every list, count, search, dashboard, notification and export it should?
2. **Read** it from every entry point: list, search, deep link, a different role.
3. **Update** it. Is the change reflected everywhere above, including cached views after going back?
4. **Delete** it. Is it gone everywhere, do counts update, is there a confirmation and an undo, and what happens to linked items?

Data showing up stale or inconsistent in one place is a finding even if the main screen is correct.

## State

- Empty (a brand-new account), exactly one item, many items (pagination, scrolling, performance), and the maximum allowed.
- First run vs returning user. Logged out vs logged in. Each role.
- Very long content in every slot: titles, names, descriptions, table cells.

## Concurrency and interruptions

- Double-click or double-submit; press Enter and click at the same time.
- Two tabs, devices or terminals editing the same item. The second save should not silently overwrite the first.
- Interrupt mid-action: refresh, back, close, lose the network, or let the session expire during a form. Then come back: is the data saved, lost, or duplicated?
- Slow network: are there loading states, can the user repeat the action by accident, are there timeouts with recovery?

## Locale and accessibility settings

A different browser/OS language, 200% zoom or large text, reduced motion, dark mode, high contrast, and number/date formats from another region.
