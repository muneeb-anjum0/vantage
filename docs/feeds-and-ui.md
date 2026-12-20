# Feeds and interface

[Project overview](../README.md) · [Architecture](architecture-and-rag.md) · [API](operations-and-api.md)

## Sources and polling

The [feed registry](../infra/feeds.yaml) lists each RSS URL, domain, category,
and rate limit. The catalog has 67 News channels from 63 publishers.
BBC, Dawn, and Ars each have more than one editorial channel. The Guardian
uses two feed URLs under one publisher entry. To add a feed, check for duplicate
URLs and verify that it returns real RSS or Atom items. Give it a stable ID
and publisher name. Set `enabled: false` to stop polling a feed.

News polls every 300 seconds by default. Research harvests hourly from Europe PMC,
PubMed, OpenAlex, Crossref, PLOS, and eight arXiv categories. The additional arXiv
categories use small Atom queries, which can return papers when the daily RSS
window is empty. Crossref and PLOS join Europe PMC and OpenAlex for live
augmentation. Each provider has its own timeout so an upstream error can leave
the other results usable. The source counters show actual indexed documents.

## React interface

News uses Signal Press, with orange ink accents on newsprint. Research uses Lab Terminal, with teal accents on archival stone. The header switches
the corpus and the theme together, and remembers the choice after reload.
The Vantage landing screen shows suggested prompts and a scrollable source strip with live counts. Research combines arXiv category counts into one chip. The News suggestions come from the story radar.
Research suggestions provide examples of questions the corpus can answer.

The browser checks server status every 30 seconds. Refresh requests an immediate
scrape for the selected domain, then polls the job until newly collected
documents become searchable. Feed outages are reported in the refresh status.

The command bar offers Instant and AI Brief. News also has a perspective
selector for sentiment. Each answer opens as a dossier with a query banner,
an executive lead, and a grid of sections chosen for the question. Its tone
or consensus meter describes the retrieved evidence. The source ledger
links directly to the documents. Follow-up questions add dossiers to the
same timeline, which links back to earlier turns.
The History dropdown opens below the header button. Ctrl+K or Cmd+K also toggles it. It searches, pins, renames, deletes,
and restores conversations in PostgreSQL. Existing saved responses are displayed
through a restricted set of elements and safe source URLs.

The Razer GTX 1060 menu shows hardware telemetry and opens the live trends panel.
Silkscreen and Pixelify Sans set the labels and headings. JetBrains Mono is
used for reading. Inter supplies the digits and telemetry values, and the fonts ship with the build. Semantic sentiment colors remain stable across both domains.

Qwen rewrites casual questions into a search phrase while the original
question stays visible. Source links show publisher names, even when
several articles come from one outlet.

The command bar pins under the header during a dossier. AI Brief runs a single SVG tracer clockwise around the solid frame. Reduced motion uses
a static accent border. Research
sources fit in one strip, and the News strip can scroll horizontally.
Refresh reports the number of new documents. RSS failures appear under
`scraper.feed_failures` in telemetry.

The floating header keeps its two control groups above the command bar.
On wider dossier views it reveals the active question and a jump-to-top button.
Both domains load their prompts and live counters into memory so switching
corpora can reuse the last successful readings.
