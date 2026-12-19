# booktree Configuration

A copy of default_config.cfg can be found under the /templates folder.  It is recommended that you create a config file for each scenario that you want to run.  I personally have 4:  audiobooks, ebooks, log mode and multi-book

### Default Config File
~~~
{
    "Config": {
        "metadata": "mam-audible",
        "matchrate": 60,
        "fuzzy_match": "token_sort",
        "log_path": "/logs",    
        "cache_path": "/config",    
        "session": "",
        "paths": [{
            "files": ["**/*.m4b", "**/*.mp3", "**/*.m4a"],
            "source_path": "/path/to/downloads",
            "media_path": "/path/to/media/library"
        }],
        "flags": {
            "dry_run": 0,
            "verbose": 1,
            "multibook": 0,
            "ebooks": 0,
            "no_opf": 0,
            "no_cache": 0,
            "fixid3": 0,
            "add_narrators": 0,
            "interactive": 1,
            "hardlink": 1 
        },
        "target_path": {
            "multi_author": "{first_author}",
            "in_series": "{author}/{series}/{series} #{part} - {title}",
            "in_series_no_part": "{author}/{series}/{series} - {title}",
            "no_series": "{author}/{title}",
            "disc_folder": "{title} {disc}"
        },
        "tokens":{
            "skip_series": 0,
            "kw_ignore": [".", ":", "_", "[", "]", "{", "}", ",", ";", "(", ")"],
            "kw_ignore_words": ["the","and","m4b","mp3","series","audiobook","audiobooks", "book", "part", "track", "novel", "disc"],
            "title_patterns": ["-end", "\\bpart\\b", "\\btrack\\b", "\\bof\\b", "\\bbook\\b", "m4b", "\\(", "\\)", "_", "\\[", "\\]", "\\.", "\\s?-\\s?"]
        }  
    }
}
~~~

| Config Path | Subpath | Description   | Suggested Value |
| ----------- | ------- | -----------   | --------------- |
| metadata    |         | Source of the metada: (audible, mam, mam-audible) | mam-audible    |
| matchrate   |         | Minimum acceptable fuzzy match rate. <br/>To increase match rate, check the matchrate values from the log, and lower this value | 60     |
| fuzzy_match |         | Fuzzy match algorithm: (partial, token_sort, ratio) | token_sort |
| log_path    |         | Where your log files will be saved. If not set, will default to "logs" | /logs (for docker), logs (for local)   |
| cache_path  |         | Where your log files will be saved. If not set, will default to "logs" | /config   |
| session     |         | MAM session cookie (`mam_id`). Leave it empty and set `MAM_SESSION` or `MAM_SESSION_FILE` instead so the cookie is not repeated in every config file; see [MAM session](#mam-session-where-the-cookie-comes-from). Can be removed once a run has saved it to the cookie store. **Note:** MAM sessions are IP/ASN-locked, so a session only works from the network it was created on. |    |
| mousehole_state_file | | Path of a [mousehole](https://github.com/t-mart/mousehole) `state.json`; when set (or `MOUSEHOLE_STATE_FILE` is set), the cookie is read from it on every run. See [MAM session](#mam-session-where-the-cookie-comes-from). |    |
| hints_file  |         | Path of a hints file (see below); same as `--hints` |    |
| flags/parse_names | | Parse the release folder/file name (`Author - Title`, `Title - Author`, `Title by Author`, `Series NN - Title`, `Title [ASIN]`, `(Unabridged)` noise) and use it for the search where the id3 tags are empty or junk (`AudioTrack 01`, `unknown artist`, or a title that just repeats the file name). `--legacy-names` turns it off. | 1 |
| pin_max_runtime_delta_min | | Refuse a pinned ASIN whose runtime differs from the expected duration by more than this many minutes (0 = off). With `pin_max_runtime_delta_pct` also set, both limits must be exceeded. See [Pin checks](#pin-checks) | 0 |
| pin_max_runtime_delta_pct | | Refuse a pinned ASIN whose runtime differs from the expected duration by more than this percentage of it (0 = off). With `pin_max_runtime_delta_min` also set, both limits must be exceeded | 0 |
| pin_narrator_veto | | 1 = refuse a pinned ASIN when the files' narrator tag names someone and none of the Audible product's narrators appears in it. See [Pin checks](#pin-checks) | 0 |
| cache/audible_positive_hours | | How long a non-empty Audible answer is reused | 720 |
| cache/audible_empty_hours | | How long an empty Audible answer (or a per-ASIN answer without a title) is reused before the query is retried | 6 |
| cache/mam_positive_hours | | How long a MAM answer with a snatched entry is reused | 168 |
| cache/mam_empty_hours | | How long an empty MAM answer (or one without a snatched entry) is reused | 24 |
| mam/min_interval_seconds | | Minimum spacing between HTTP requests to MAM (cache hits are free) | 6 |
| mam/max_queries_per_run | | Runaway guard: maximum MAM searches in one run (one container invocation); further searches are skipped with a message and those releases stay unmatched until the next run (0 = unlimited). The 6-second spacing is the real safety net; this only stops a loop | 3000 |
| mam/accept_unsnatched | | 1 = when the MAM file-name searches return rows but none marked as snatched by you, accept the one row that passes the file type, author and title checks (no extra MAM request; see [Unsnatched MAM matches](#unsnatched-mam-matches-mamaccept_unsnatched-default-off)) | 0 |
| json_log | | Path of a JSON-lines run log, or `true` for `booktree_log_<timestamp>.jsonl` next to the CSV; same as `--json-log` | |
| refresh | | List of releases (name or path) to re-process ignoring cached answers and the processed marker; same as `--refresh` | |
| pins | | List of `RELEASE=ASIN` strings: use that Audible ASIN for the release and re-process it now; same as `--pin` (see [Correcting a match](#correcting-a-match)) | |
| remember_pins | | With `pins`: write each pin that matched a release into `hints_file` after the run; same as `--remember` | 0 |
| notify/ntfy_url | | [ntfy](https://ntfy.sh) topic URL to post the run summary to; empty = off. Token via `NTFY_TOKEN` (or `notify/ntfy_token`). See [After the run](#after-the-run-notifications-audiobookshelf-scan-dedupe) | |
| notify/on | | When to post: `always`, `unmatched` (unmatched books or a failure), `failure` | unmatched |
| notify/heartbeat_url | | URL fetched (GET) after a clean run: an Uptime Kuma push URL, healthchecks.io ping, ... | |
| abs/url | | Audiobookshelf base URL; with `abs/library_id` and `ABS_API_TOKEN` (or `ABS_API_TOKEN_FILE`) a library scan is requested after a run that created hardlinks | |
| abs/library_id | | The Audiobookshelf library to scan | |
| abs/scan | | Set to 0 to keep the `abs` settings but not trigger scans | 1 |
| dedupe_roots | | Directories of already-filed books; a matched release whose files are already hardlinked under one of them is reported instead of hardlinked again | [] |
| paths       |         | This is a *list* of folders and files to be processed              |
| | files               | File patterns to be searched | ["\*\*/\*.m4b", "\*\*/\*.mp3", "\*\*/\*.m4a"]    |
| | source_path         | Unorganized folder location | /path/to/downloads   |
| | media_path          | Organized media folder location | /path/to/ABS/library |
| flags       |         | These flags can be overriden via command line arguments |     |
| | dry_run             | --dry-run, Dry run only, files are not actually hardlinked  | 0    |
| | verbose             | --verbose, Display info and debug information on the screen | 1    |
| | multibook           | --multibook, If true, assumes each file is a book | 0    |
| | ebooks              | --ebooks, If true, bypasses audible search | 0    |
| | no_opf              | --no-opf, If true, skips OPF file creation | 0   |
| | no_cache            | --no-cache, If true, processes the files even if they've been processed before | 0    |
| | fixid3              | --fixid3, If true, overrides and fixes the id3 title data | 0    |
| | add_narrators       | --add-narrators, If true, includes the narrators in the Audible search | 1   |
| | interactive         | --interactive, If true, prompts user to choose if search returns multiple rows | 0   |
| | hardlink            | --hardlink, If true, creates hardlinks. If false, creates copy | 1   |
| target_path  |        | |     |
| | multi_author        | How to handle the Author folder for multi-author books: first_author, authors, "", "Static folder name" | first_author   |
| | in_series           | Format of the generated tree for books in a series | {author}/{series}/{series} #{part} - {title}   |
| | in_series_no_part   | Format for books in a series whose part number is unknown (a novella collection, a companion book): `in_series` would render `{part}` empty and leave `Series # - Title`. Set it to your `in_series` value to keep that | {author}/{series}/{series} - {title}   |
| | no_series           | Format of the generated tree for books that are NOT in a series | {author}/{title}    |
| | disc_folder         | Format of the folder name for multi-disc books (files whose parent folder is `cd N`, `disc N`, `disk N` or `part N`, including a codec or bitrate folder under those: `cd1/MP3/`, `cd1/MP3/64k/`) | {title} {disc}    |
| tokens      |         | |    |
| | skip_series         | Used when fixid3 is true and an alt Title is generated from the id3-series data | 0   |
| | kw_ignore           | Characters ignored when generating keywords for search | | [".", ":", "_", "[", "]", "{", "}", ",", ";", "(", ")"]    |
| | kw_ignore_words     | Characters ignored when optimizing keywords for search| ["the","and","m4b","mp3","series","audiobook","audiobooks", "book", "part", "track", "novel", "disc"]    |
| | title_patterns      | Regexes removed when an alt Title is generated from bad id3 data. Note the JSON escaping: a word boundary is `"\\b"`; `"\bpart\b"` is the word between two backspace characters and never matches (upstream's template shipped it that way; booktree now reads such a pattern as the intended `\b` and says so once) | ["-end", "\\bpart\\b", "\\btrack\\b", "\\bof\\b", "\\bbook\\b", "m4b", "\\(", "\\)", "_", "\\[", "\\]", "\\.", "\\s?-\\s?"]    |


## MAM session: where the cookie comes from

booktree needs your MAM session cookie (`mam_id`) for `mam` and `mam-audible`. It is looked up in this order, and
the first one MAM accepts is used for the run:

1. **mousehole state file**, when `Config/mousehole_state_file` or the environment variable `MOUSEHOLE_STATE_FILE`
   names one. [mousehole](https://github.com/t-mart/mousehole) keeps the cookie valid as your IP changes, so booktree
   reads the file on every run and sends the value verbatim, as mousehole does. Both mousehole's current file
   (`{"version": 2, "cookie": "..."}`) and its legacy one (`{"currentCookie": "..."}`) are understood. Nothing is
   written back, and a rotated cookie is not copied anywhere: mousehole owns it. Mount mousehole's state directory
   read-only into the booktree container, for example `-v /path/to/mousehole:/mousehole:ro` with
   `"mousehole_state_file": "/mousehole/state.json"`. Note mousehole's own caveat: MAM may rotate the cookie value
   when a client calls it, and a rotation booktree receives is not written back to mousehole's file. If your
   mousehole session drops after booktree runs, give booktree a MAM session of its own (option 3) instead of
   sharing mousehole's.
2. **cookie store** `<log_path>/cookies.json`: the cookie MAM last handed back to booktree (MAM rotates the value).
   Written by booktree with mode 0600 after a successful check; removed when MAM rejects it (not when MAM merely
   could not be reached). It replaces upstream's
   `cookies.pkl`, a pickle that was loaded from a shared directory on every run (loading a pickle runs whatever is
   in it); an existing `cookies.pkl` is deleted, never loaded, and the next run re-validates from the config.
3. **`Config/session`**, or when that is empty the environment variable `MAM_SESSION`, or the first line of the file
   named by `MAM_SESSION_FILE` (a docker/compose secret). This lets all your config files leave `session` blank and
   the cookie live in one place: `docker run -e MAM_SESSION_FILE=/run/secrets/mam_session ...` or
   `-e MAM_SESSION=...`.

The cookie value is never printed; messages name the source (`Checking MAM cookie from the mousehole...`). MAM
sessions are IP/ASN-locked: a cookie created on one network does not work from another.

## Exit codes

| code | meaning |
|---|---|
| 0 | every configured path was processed (matched or not) |
| 1 | an unhandled error; the traceback is on stdout/stderr and, with `--json-log`, a final `run` record carries `exit_code` and `error` |
| 2 | configuration or input problem: config file missing or unreadable, `paths` not a list of `files`/`source_path`/`media_path` objects or naming a `source_path`/`media_path` that does not exist, a hints file that is missing, unreadable or invalid, a malformed `--pin`, a `pin_max_runtime_delta_min`/`pin_max_runtime_delta_pct` that is not a number >= 0 or a `pin_narrator_veto` other than 0/1, `--remember` without a hints file, an invalid `notify`/`abs`/`dedupe_roots` setting, a `log`-mode input file that does not exist, or no MAM session accepted (including MAM unreachable at start-up) |
| 130 | interrupted |

## Hints file (`--hints <json>` or `Config/hints_file`)

A hints file lets something that knows more than the id3 tags (a request tracker, a review UI, you) steer the
Audible match per release without touching the files. It is a JSON object keyed by the release as booktree names
it (the folder under `source_path`, or the file name for a loose file), by the full path of the release folder, or
by the full path of any file in it:

~~~
{
  "Megan Fate Marshman - Relaxed.m4b":           {"asin": "B0C5Q9XJ1K"},
  "/data/downloads/complete/audio/Some Folder":  {"candidates": ["B0ABC12345", "B0DEF67890"], "duration_min": 541},
  "Brad Thor - Takedown Unabridged - Complete":  {"title": "Takedown", "authors": ["Brad Thor"], "duration_min": 612}
}
~~~

| field | meaning |
|---|---|
| `asin` | Pinned ASIN. Authoritative: the Audible product is accepted without the title/author check (a runtime mismatch is only warned about unless the [pin checks](#pin-checks) are on). If Audible has no usable product for it, or a pin check refuses it, the normal search runs. |
| `candidates` | Up to 10 ASINs, chosen by the caller (no title/author check). Each is fetched by ASIN; among those whose runtime is within 2 minutes of the expected duration the highest fuzzy score wins, then the closest runtime; if none is within 2 minutes, the best fuzzy score above `matchrate`. A candidate with the right runtime is accepted at any score, so only list candidates you would accept. |
| `duration_min` | Expected runtime in minutes. Defaults to the total duration of the release's files. |
| `title`, `authors` | Used for the Audible search instead of the id3 title/artist (at most 300 characters, 10 authors). A hinted `title` is used as-is, also with `--fixid3`. The logged `id3-*` columns still show the file's own tags. |

`--pin RELEASE=ASIN` (repeatable; `Config/pins` as a list) is the one-line form for the commonest correction: it is
the same as a hint `{"asin": ASIN, "refresh": true}` for that release, so the release is re-processed now, ignoring
its cached answers and its "already processed" marker, with the Audible product taken as authoritative; with
`--remember` (`Config/remember_pins`) the pin is written into this file afterwards. See
[Correcting a match](#correcting-a-match). A pin overrides an `asin` in the hints file for the same release. A pinned
or refreshed release is scanned even when it is older than `Config/last_scan`, and is filed even when `dedupe_roots`
finds its files already in a library (that copy is usually the wrong match being corrected). Pins apply to the normal
(hybrid) modes; in `log` mode a row with `isMatched=True` is re-filed as logged and the `id3-asin` column is the way
to change its ASIN.

An invalid hints file (or one over 16 MiB) stops the run before anything is processed. Path keys are matched
against files under `source_path` only; a key such as `/data` never matches. In `log` mode (`fix.csv`) a non-empty
`id3-asin` column is treated as a pinned ASIN; each row is processed on its own, so fill the column on every row of
a multi-file release, and blank the `paths` column when re-pinning a row that was previously matched to the wrong
book (otherwise the old target folder is reused).

For a pinned match the `adb-matchRate` column holds the informational fuzzy score of the Audible product against the
file's own tags, which may be well below `matchrate`; `isMatched` is `True` regardless.

An `asin` entry in a hints file given with `--hints` on the command line that matched no release is reported at the
end of the run (`Warning: --hints entry '...' (ASIN ...) matched no release in this run`), as an unmatched `--pin` is.
A hints file configured as `Config/hints_file` is a standing list of corrections and is not checked this way.

### Local download handoffs

In Audible-only mode, a caller that knows which download belongs to a request can supply a standalone
`handoff` hint. Key it by the absolute path of an audio file. List every audio file in the same Booktree
group with its exact size in bytes, using paths visible inside Booktree.

```json
{
  "/data/incoming/Release/audio.m4b": {
    "handoff": {
      "asin": "B012345678",
      "files": {"/data/incoming/Release/audio.m4b": 123456789}
    }
  }
}
```

A handoff uses only the requested catalog product. No title or author comparison is required.
A changed file set or size, a symlink, a conflicting ASIN tag, missing duration, a different or unavailable
product, or a configured pin veto leaves the release unmatched for review. No fuzzy fallback runs in that
case. Normal caching and library deduplication still apply. An explicit operator pin on the same key wins.
Files without a handoff follow the usual matching rules.

### Pin checks

A pin is only as good as whoever chose it. When pins come from a script or another tool rather than from you
looking at the book, two optional checks (all off by default) can refuse a pin that contradicts the files. A
refused pin is not used: booktree prints why and falls back to the normal search for that release, exactly as when
Audible has no product for the ASIN.

* **Runtime.** `Config/pin_max_runtime_delta_min` and `Config/pin_max_runtime_delta_pct` compare the Audible
  runtime with the expected duration (the hint's `duration_min`, else the total duration of the release's files).
  With one limit set, exceeding it refuses the pin. With both set, a pin is refused only when it exceeds both, so a
  few minutes cannot refuse a short book and a few percent cannot refuse a long one: `20` and `8` keep an 18-minute
  difference on a 212-minute book (8.5 %) and a 60-minute difference on a 48-hour book (2 %), and refuse an
  abridged edition 230 minutes shorter than a 10-hour file. Leave `duration_min` out of a hint when you want the
  check to compare against the files: with it, the check compares two figures you supplied.
* **Narrator.** With `Config/pin_narrator_veto: 1`, a pin is refused when the files' narrator tag (`composer`)
  names someone and none of the Audible product's narrators appears in it. The comparison is by surname, ignores
  order, initials, accents and suffixes (`Ganser, L.J.` agrees with `L. J. Ganser`), strips a credit prefix
  (`Read By:`), and treats a missing tag, a placeholder (`Unknown`, `Full Cast`, `Virtual Voice`) or a publisher
  name (`Penguin Audio`, `HarperAudio`, `... Publishing`) as no evidence, so it never refuses on those. The same
  goes for the book's author in the narrator tag (a common MP3 convention), unless the author also narrates the
  product, and for a product whose narrator names cannot be compared (initials only, or a script with no Latin
  letters). Different narrators usually mean a different recording of the same title under another ASIN.

stdout for a refusal (indented lines name the product, the last line the outcome):

~~~
	Refusing pinned ASIN B0XXXXXXXX: runtime 492min differs from expected 300min by 192min (64%) (limits 20min and 8%)
	Refusing pinned ASIN B0XXXXXXXX: tagged narrator(s) George Guidall not among the product's Simon Vance
Pinned ASIN B0XXXXXXXX refused on runtime, falling back to search
~~~

The outcome line names every reason that applied (`refused on runtime`, `refused on narrator`,
`refused on runtime and narrator`); with only `pin_max_runtime_delta_min` set the wording is the same as before
these options existed.

Duration is evidence in every search: among results that pass the title/author check and the `matchrate`
threshold, a result whose Audible runtime is within 2 minutes of the expected duration is preferred over one that
is not; results with equal scores prefer the closer runtime. With no runtime information (files report no duration)
the behaviour is unchanged: the first highest score wins.

## Correcting a match

booktree processes a release once: after a match is filed, a processed marker is written for that release
(`__cache__/book/...`, no expiry) and later runs print `Skipping: ... already processed`. booktree never reads or
writes Audiobookshelf's database; it only creates the folder, the hardlinks and a `metadata.opf` at filing time.
So a wrong match is not re-applied on the next run, and a correction is never undone by booktree.

**Wrong metadata, files landed somewhere acceptable.** Use Audiobookshelf's own *Match* on the item. ABS keeps
that in its database and only re-reads a `metadata.opf` when the file itself changes, which booktree will not do
for a processed release. The folder name stays whatever the wrong match produced.

**Wrong book altogether** (wrong `Author/Title` folder and OPF), or a release that never matched:

~~~
booktree.py /Config/config.json --pin "Author - Title=B0C5Q9XJ1K" --remember
~~~

* `--pin RELEASE=ASIN` re-processes that release only, with the Audible product taken as authoritative: correct
  folder, correct OPF, the processed marker, cached answers, `last_scan` and `dedupe_roots` all bypassed. `RELEASE`
  is the name booktree prints after `Processing:` (the `book` column of the CSV), or the release's full path.
  Repeatable. A malformed pin stops the run (exit 2); one that matched no release is reported at the end.
* `--remember` writes each pin whose Audible product was accepted for a release into the hints file
  (`Config/hints_file` or `--hints`) as `{"asin": "..."}`, so the correction also survives `--no-cache` or a cache
  wipe. A pin Audible could not resolve is reported and not written (the run fell back to the normal search). Other entries and other fields of
  the same entry are kept; the file is rewritten atomically after the run; a file that cannot be parsed is never
  overwritten, and a dry run only announces what it would write. It needs a hints file path (exit 2 otherwise)
  and the file must exist, so start one with `{}`. Without `--remember` a pin lives only in that command line.
* The old, wrong folder stays: booktree never deletes anything under `media_path`. Remove it by hand (the files
  are hardlinks, the download is untouched); Audiobookshelf drops the item on its next scan and picks the new
  folder up (`abs` below triggers that scan).

The hints file is the persistent corrections table: plain JSON, read on every run, applied whenever that release
is processed. `--remember` is a convenience for filling it; editing it by hand is equally fine.

## After the run: notifications, Audiobookshelf scan, dedupe

These replace the wrapper scripts a hook or timer otherwise needs around booktree. All are off until configured,
all are best effort: a dead endpoint is reported on stdout and never changes the outcome or the exit code.

~~~
"notify": {
    "ntfy_url": "https://ntfy.sh/your-topic",
    "on": "unmatched",
    "heartbeat_url": "https://kuma.example/api/push/abc123?status=up&msg=booktree"
},
"abs": {
    "url": "http://audiobookshelf:13378",
    "library_id": "lib_c1u58o0jxtgb3nkj2y",
    "scan": 1
},
"dedupe_roots": ["/data/media/audiobooks"]
~~~

**Notifications** (`notify`): after the last path, one message is posted to the ntfy topic. `on` decides when:
`always`; `unmatched` (the default) when at least one book is unmatched or the run failed; `failure` only when the
exit code is not 0. The message says how many books matched, lists up to ten unmatched releases, how many files
were hardlinked and the CSV path; a failed run carries the exit code and the error. Priority is `high` for a
failure, `default` when books need review, `low` otherwise. Release names in the message are cut at 120
characters and the whole message at ntfy's size limit. A token for a protected topic comes from the environment
variable `NTFY_TOKEN` (or `notify/ntfy_token`). The `heartbeat_url` is fetched only after a clean run (exit 0), so a
monitor that expects the push notices a failed or missing run. Neither URL is printed: an ntfy topic name and a
push URL's token are what lets anyone post to them. The message names your downloads and host paths, so use a
token-protected or self-hosted topic over https rather than a guessable public one. Requests time out after 10
seconds, are not retried and do not follow redirects.

**Audiobookshelf scan** (`abs`): when a run created hardlinks (not in a dry run, not when nothing was new),
`POST <url>/api/libraries/<library_id>/scan` is sent with the API token from `ABS_API_TOKEN` or the first line of
the file named by `ABS_API_TOKEN_FILE` (docker/compose secret), so new books appear without waiting for the
folder watcher. A missing token or library id is a configuration error (exit 2) rather than a silently skipped
scan (the id may contain letters, digits, `-` and `_` only). Nothing else is read from or written to Audiobookshelf.

**Dedupe** (`dedupe_roots`): booktree files a book by hardlinking its files, so two folders hold the same book
when their media files are the same inodes. Before hardlinking a matched release, its source files are looked up
in an index of the media files under the listed directories (built once per run); if one is found, the release
is reported (`Already in the library at ...; not hardlinking ...`, `already_filed` in the JSON log) and left
alone, but still logged as matched (with its target path) and marked processed. A release counts as filed only
when every one of its files is in the same library book folder (`Title/cd1`, `Title/cd2` disc subfolders count
as `Title`), so an interrupted or split filing (discs left under two different matches) is completed on the next
run; symlinks in a library do not count. Nothing is ever deleted. Typical values are your
`media_path` (stops a second config from filing a clone of a book the first one already filed) or the libraries
of other users on the same server. A root that contains, or lies inside, a `source_path` is refused, because the
downloads themselves would then count as already filed.

## Release-name parsing (`flags/parse_names`, default on; `--legacy-names` to disable)

Upstream searched Audible with the whole file name as the title when the id3 tags were missing, so
`Megan Fate Marshman - Relaxed.m4b` became `title: megan fate marshman relaxed` and found nothing. booktree now
parses the release name (the folder under `source_path`, or the file name for a loose file; for `cd1/` layouts
the release folder, and those discs are grouped as one book) into title, author(s), series/part and ASIN,
recognising `Author - Title`, `Title - Author`,
`Title by Author`, `Author-Title`, `Author - Series NN - Title`, `Series NN - Title - Author`, `Title, Series Book N`,
`Title [ASIN]`, `Title [ISBN10]`, `Title [Series NN]`, `Last, First` author order, leading track numbers, and
strips `(Unabridged)`, `[M4B]`, bitrates, trailing years and "X narrator" fragments.

The parse is used only where the tags are junk: an empty or `AudioTrack 01`-style title, or one that merely repeats
the file name, is replaced by the parsed title; `unknown artist`/empty authors by the parsed authors; a missing ASIN
by a bracketed one. Good tags are never overridden, hints take precedence, and the logged `id3-*` columns always
show the file's own tags. Title and author are sent to Audible as separate fields, and a result must then agree
with the parsed title (a same-author book with another title is rejected). When an attempt finds no acceptable
match the next one runs, bounded and cached like any other query: the swapped reading when `Title - Author` and
`Author - Title` are equally plausible, then the title alone (pen names, translators), and finally the search
exactly as upstream performed it with the file's own tags, so a wrong parse can add a match but never lose one.
The MAM ranking uses the same parsed values; the MAM query string is unchanged.

An ASIN in the tags (or in `[brackets]` in the release name) is looked up directly first. When Audible has no
product for it (a withdrawn or duplicate listing is answered with a bare `{asin, asset_details, is_vvab}` record)
or the product fails the title/author gate, the file is searched by title and author as if it carried no ASIN,
with the same gates and duration check; the log says `Tagged ASIN X gave no usable Audible match; searching by
title and author instead`. A live tag is accepted on the first call and costs no extra query.


## Caching, MAM traffic, `--refresh`

Search answers are cached under `cache_path/__cache__/{audible,mam}/<sha256 of the query>` in the API's own JSON
(same files and names as upstream; tools that read them keep working). Upstream kept every Audible answer forever,
so one transient or malformed query became a permanent miss, and never cached empty MAM answers, so every
unmatched release queried MAM again on every run. Entries now expire by age and kind (`cache/*_hours` above);
errors and HTTP failures are never cached; an Audible per-ASIN answer without a title and a MAM answer without a
snatched entry count as empty. Every HTTP request to MAM is spaced `mam/min_interval_seconds` apart, which is the
protection that matters; `mam/max_queries_per_run` (3000) exists only to stop a runaway process. An unmatched
release costs two searches (the initial one and the widened retry), so 3000 covers a first run over about 1,500
unmatched releases.

Note for existing installations: cache entries older than their TTL are retried the next time a release that
uses them is processed. Releases already matched and hardlinked are never re-searched (their processed marker does
not expire), so the first run after upgrading re-queries only the releases that are still unmatched, 6 seconds
apart, and afterwards once per TTL.

`--refresh RELEASE` (repeatable; or `"refresh": true` in a hint) re-processes one release: its cached answers and
its "already processed" marker are ignored while everything else is served from cache. `--no-cache` still does this
for the whole run.

### Unsnatched MAM matches (`mam/accept_unsnatched`, default off)

The MAM pass searches MAM's file-name index for the release's file name (with its authors, then without) and keeps
only torrents MAM marks as snatched by you (`my_snatched`), so the match is the torrent you downloaded. booktree
usually runs minutes after a download completes (a download-complete hook), and MAM sets that mark minutes to hours
later: the search finds the release's own torrent, not yet marked, and the release stays unmatched in the MAM pass
(seen with every MAM-pass miss in October 2026, such as *Before She Knew Him* by Peter Swanson).

With `"mam": {"accept_unsnatched": 1}`, when neither file-name search returned a snatched row but they did return
rows, booktree looks at those same rows (no extra MAM request; same cache) and accepts one when it is the only row,
by MAM id, that passes all of these checks:

* the release's file type (`m4b`, `mp3`, ...) is among the row's file types;
* one of the release's authors (id3, or parsed from the release name where the tags are junk) is one of the row's
  authors, by the same name comparison used for snatched rows;
* the same title: main titles with a token-sort ratio of 90 or more and the same numbers (also written out, as roman
  numerals or as "Book N"); the same production (abridged, dramatised, GraphicAudio, full cast); matching subtitles
  when both have one; no subtitle that only the release has; and a subtitle that only MAM has only when it is the
  name of that torrent's own series and names no bundle or part;
* the same series position: a "Book N" written in one title must appear in the other title or among the other
  side's series parts (MAM's `series_info` for the row, the release's own series tags), otherwise the row is refused.

So *The Viscount and the Witch* is not *The Witch*, *Cradle: Soulsmith* is not *Cradle: Unsouled*, *Part 1* is not
*Part 2*, *Volume II* is not *Volume I*, *Dune: The Complete Saga* and *Dune: Part One* are not *Dune*, *Mistborn:
Secret History* is not *Mistborn*, *Mother of Learning, Book 2* is not a row *Mother of Learning* that MAM lists as
part 3, while *Leviathan Wakes* (tagged The Expanse #1) is the row *Leviathan Wakes: The Expanse, Book 1* in the
series The Expanse.

Two or more passing rows are ambiguous and none is used; a snatched row is always used as before. MAM rows carry no
runtime, so these checks are the only protection: in `mam-audible` the Audible search that follows is built from
the MAM match's title and authors, and the Audible runtime there is a preference, not a rejection, so a wrong MAM
match would carry through. Nothing is checked with `flags/verbose` 0 and `flags/ebooks` 0, where booktree does
not rank MAM results at all. stdout says `No snatched MAM match; using the only unsnatched one that passes the checks: <title> by
<authors>`; the JSON log marks such a book with `mam_attempt: "unsnatched"` (and `match.attempt` is
`mam-unsnatched` when the MAM record is the one filed).

It is off by default because it accepts a MAM torrent not marked as yours, judged by file type, author and title
alone. Turn it on for the config that uses `mam` or `mam-audible` if booktree runs right after downloads complete.

## JSON run log (`--json-log [PATH]`)

In addition to the CSV, one JSON object per line: a `book` record per processed release and a final `run` record.
The CSV columns, file name and stdout are unchanged; the JSON log is the structured replacement for scraping them.

~~~
{"type": "book", "schema_version": 1, "run": "20260915031500", "release": "Megan Fate Marshman - Relaxed.m4b",
 "release_path": "/data/downloads/complete/audio", "files": [{"path": "...", "duration_s": 14670.2, "hardlinked": true}],
 "id3": {"asin": "", "title": "", "authors": [], "narrators": [], "duration_s": 14670.2},
 "parsed_name": {"title": "Relaxed", "authors": ["Megan Fate Marshman"], "series": "", "part": "", "asin": ""},
 "hint": null, "pinned_asin": "", "matched": true, "metadata_source": "audible",
 "match": {"asin": "B0C5Q9XJ1K", "title": "Relaxed", "authors": ["Megan Fate Marshman"], "narrators": ["..."],
           "series": "", "part": "", "runtime_min": 244, "match_rate": 100, "attempt": "parsed"},
 "expected_duration_min": 244.0, "runtime_delta_min": 0.0, "target_path": "/data/Audiobooks/Megan Fate Marshman/Relaxed",
 "hardlinked": true, "already_filed": null, "mam_count": 1, "audible_count": 1,
 "queries": [{"kind": "mam", "cache_key": "<sha256>", "cached": false, "expired": false, "results": 1, "text": "..."},
             {"kind": "audible", "cache_key": "<sha256>", "cached": false, "expired": false, "results": 1,
              "asin": "", "title": "Relaxed", "authors": "\"Megan Fate Marshman\"", "keywords": "relaxed megan fate marshman"}]}
{"type": "run", "schema_version": 1, "run": "20260915031500", "started_utc": "...", "finished_utc": "...",
 "metadata": "mam-audible", "books": 3, "matched": 2, "unmatched": 1, "hardlinked_files": 4,
 "mam_queries": 2, "audible_queries": 3, "csv": "/logs/booktree_log_20260915031500.csv", "exit_code": 0}
~~~

`match.attempt` says what produced the match: `pinned`, `candidates`, `parsed`, `parsed-authors`, `swapped`,
`title-only`, `legacy` (upstream's own search), `mam`, `mam-unsnatched` (the MAM match is a torrent not yet marked snatched, `mam/accept_unsnatched`; see also `mam_attempt`), or `log` (taken from the input log in `log` mode).
`queries[].cache_key` is the hash printed in `Checking cache: <kind>/<hash>`; a query that failed carries `error`,
one skipped by the MAM budget carries `skipped`. `id3.duration_s` is the first file's duration while
`expected_duration_min` is the whole release. One `run` record is written per `paths` entry. Give the path as
`--json-log=PATH`, or put `--json-log PATH` after the config file (argparse would otherwise take the config file
as the path).
