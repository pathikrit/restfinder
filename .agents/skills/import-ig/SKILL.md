---
name: import-ig
description: Parse one or more Instagram or TikTok NYC-metro restaurant recommendation posts, including videos, reels, and image carousels, then consolidate grounded venue extraction and Neon matches for human review and import only the approved sources transactionally. Use for posts that recommend restaurants, bars, coffee shops, desserts, fast food, or speakeasies in RestFinder.
---

# Import IG

Use `src/restfinder/social_video.py`; do not write ad hoc SQL or infer Neon IDs
with a model. Read the repository `AGENTS.md` before starting.

No `import` command or `--import-db` use is allowed while preparing or reviewing
drafts. A human must explicitly approve the final displayed table for either a
single source or an entire clearly enumerated batch before restaurant/reference writes.
Recording successful parsing metadata, including zero-result outcomes, is part of
the requested ingest workflow and does not approve restaurant imports.

## Choose the workflow

- For one URL, prepare and review that source directly.
- For multiple URLs, use the delegated batch workflow below. Deduplicate by
  platform and stable post ID before assigning work. A final batch approval may
  authorize all displayed selected drafts; separate per-post approvals are not
  required unless the user requests them.

## Status preflight

Before downloading or analyzing each source, run:

```bash
PYTHONPATH=src uv run python -m restfinder.social_video status "POST_URL"
```

Status is read-only and identifies an Instagram post consistently across
canonical `/<kind>/<post-id>/` and creator-prefixed
`/<username>/<kind>/<post-id>/` paths. If it reports `Imported: yes`, retain the
existing rows for the final summary and skip download, analysis, and model use.
Also skip `Parsed: yes` zero-result sources. For parsed sources awaiting import,
reuse the local reviewed draft or the stored database draft; do not reanalyze.
Only analyze an existing source after the user explicitly authorizes reimport;
a general batch-import request is not reimport approval.

If a supplied URL is rejected because a platform changed its post URL format,
treat that as parser maintenance rather than asking the user to rewrite it.
Resolve redirects without credentials and, when needed, inspect the visible
post in the in-app Browser. Verify that the final HTTPS host is still an allowed
Instagram or TikTok host and that the URL has a stable post identifier. Make the
smallest necessary change to `social_identity`, its path regex or host allowlist,
and focused tests in `tests/test_social_video.py`; document the supported shape
here. Run the social-video tests and skill validator, then retry `status`. Never
accept arbitrary hosts, derive identity from untrusted query parameters, or
extract browser cookies, tokens, or session storage. If identity cannot be
verified, stop and request the canonical post link instead of weakening
validation.

## Delegated batch preparation

The primary agent owns authorization and restaurant/reference writes. Delegated
analysis may record successful parsing metadata under the same completion rules.

1. Normalize and deduplicate the URLs, then divide only the non-imported sources
   into disjoint, bounded groups. Delegate groups to available subagents when
   doing so reduces latency. Every delegated task must prohibit `import`,
   `--import-db`, manifest edits, commits, pushes, and browser credential access.
2. Each subagent runs status before analysis, prepares drafts only for new or
   explicitly authorized reimport sources, and returns a structured inventory:
   original URL, canonical reference, existing-import rows or draft path,
   inspect table, carousel count verification, and any failure or ambiguity.
3. Draft filenames are stable by platform and post ID, so never assign one post
   to multiple agents. Subagents may write distinct ignored drafts and carousel
   captures in `.restfinder/`; they must not edit shared code unless assigned a
   separate parser-maintenance task.
4. The primary agent reads every returned draft itself, reruns `inspect`, and
   consolidates all rows. Resolve failures and corrections before asking for
   approval. Do not allow an agent's summary to substitute for primary review.

## Parsing coverage and memory

Treat each post as potentially containing many places. Extract every grounded
venue across speech, captions, overlays, every video segment, and every slide;
one frame or slide can list multiple venues. Do not stop after the first place.
Reconcile numbered lists and deduplicate repeated mentions, preserving evidence.

Persist successfully parsed URLs in the database by platform and stable post ID,
including completed posts with zero eligible restaurants. Check this ledger before
downloading or spending model tokens. Skip completed zero-result posts; reuse
saved drafts for parsed posts awaiting review. Creator-prefixed Instagram URLs
and alternate TikTok creator paths for the same post must share an identity.
Do not record access failures, model timeouts, incomplete carousels, or unreviewed
partial extraction as successful zero-result parsing. Preserve failure reasons
separately so a retry remains possible. If a completed draft is later found to
have incomplete coverage, use `invalidate-reviewed "POST_URL" --reason "..."`
to retain its draft while marking it incomplete before repairing the analysis.

For slides, scroll or advance from the first through the last slide and verify
the displayed slide count; inspect all places on each slide. A cover or headline
is not complete evidence. If any slide is inaccessible, mark the source blocked
and request the complete media rather than caching an empty result.

## Analyze a source

For a video, analyze the post directly (successful analysis records parsing
metadata, including zero results, without importing restaurants):

```bash
PYTHONPATH=src uv run python -m restfinder.social_video analyze "POST_URL"
```

The downloader intentionally uses no browser cookies. If public access fails,
ask the user to attach the media, then retain its original URL:

```bash
PYTHONPATH=src uv run python -m restfinder.social_video analyze \
  "path/to/media.mp4" --source-url "POST_URL"
```

For an Instagram `/p/<id>/` carousel or TikTok photo-mode post, do not analyze
only its cover. First try the URL command; the downloader can return multiple
ordered images. Confirm the draft's `media_item_count` against the visible slide
count. If the counts differ or public download fails, use the in-app Browser to
traverse from the first through last slide, tracking the visible counter and
verifying every capture is distinct. Never inspect cookies, tokens, or session
storage.

Save media-only slides in order under the ignored
`.restfinder/carousels/<platform>-<post-id>/` directory as `slide-001.png`, etc.
Exclude comments and page UI, and save the visible caption verbatim as
`caption.txt`. If any slide cannot be captured, request all slides or a ZIP and
do not analyze a partial carousel. Analyze the complete directory with:

```bash
PYTHONPATH=src uv run python -m restfinder.social_video analyze \
  ".restfinder/carousels/<platform>-<post-id>" --source-url "POST_URL" --complete-media
```

Only pass `--complete-media` after verifying every slide. To record a completed
manual review with zero results, use `record-reviewed "POST_URL" --reason
"Complete review: no eligible venues"`; for reviewed drafts add `--draft PATH`.
Never use this command for access failures or partial media. `--reanalyze`
requires explicit reanalysis authorization for a previously parsed source.

## Review and approval

Read each generated `.restfinder/video-drafts/<platform>-<post-id>.json` and run
`inspect`. For carousels, confirm all slides and reconcile ranks across slides.
For every venue, review the spoken, overlay, and caption evidence; six-way type;
address; current Neon type; match method; and proposed action. Never use
decoration, food photography, or an unlabeled storefront alone as identity.

A user may exclude a row with `"selected": false`, change its type, or select a
specific Neon ID from an ambiguous result. Do not create a fallback while a
plausible canonical match remains ambiguous. Every selected row must be
`matched` or a reviewed NYC-metro `fallback` before approval. The metro boundary
matches enrichment's regional bounds (`-74.50…-73.20`, `40.40…41.20`) and
includes nearby cities such as Jersey City; do not reject those venues merely
because they are outside the five boroughs.

For a batch, display one consolidated final review grouped by source and include
all selected venues, proposed type changes and fallbacks, existing sources that
will be skipped, and failed or blocked sources. State the exact number of drafts
and selected rows the approval will authorize. Ask for explicit approval of
that displayed batch. Analysis, corrections, or approval of a different batch
never authorize a Neon write.

For large batches, generate the review artifact deterministically with
this skill's `scripts/render_batch_review.py`. Supply a JSON inventory containing
each source's `line`, `url`, `classification`, `reason`, and optional `draft`,
`reviewed`, and existing `restaurants`. Classify only reviewed nonempty drafts as
`ready`; enumerate existing, excluded, blocked, and pending sources explicitly.
Run from the repository with `PYTHONPATH=src uv run python
.agents/skills/import-ig/scripts/render_batch_review.py INVENTORY --output STEM`.
Read the rendered artifact before presenting it. The JSON includes draft hashes
so approval can be tied to the exact reviewed contents.

## Import and audit after approval

Only after explicit approval, import each approved draft with its stable
manifest path:

```bash
PYTHONPATH=src uv run python -m restfinder.social_video import \
  ".restfinder/video-drafts/<platform>-<post-id>.json" \
  --manifest "imports/videos/<platform>-<post-id>.json" --import-db
```

Import sources sequentially so a failure has a clear boundary. Stop on failure;
do not claim the remaining sources were imported. Audit every reported
reference, type, and fallback count, then read back all rows using each exact
source identity. After the approved batch finishes, run `make test` and
`make build` once.

Do not add this one-time workflow to Makefile or CI targets. Do not commit or
push unless the user asks.
