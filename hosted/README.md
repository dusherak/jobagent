# Hosted version

The same website as a private page on claude.ai, so it opens on your phone or any laptop. Only you can open it, unless you share it.

| | On your Mac | Hosted |
|---|---|---|
| Tracker, documents, interview practice | yes | yes |
| Finding jobs | reads about 160 employer job boards | Claude plans up to five searches from your profile and runs them; press again for more. Only search results are read, so it never says "eligible", only "check" |
| Job posting | reads the link | paste the posting's text (a page can't open other sites) |
| Gmail check | read-only | read-only, through your Gmail connector on claude.ai |
| PDFs | Chrome | made in the page, with real selectable text |
| Attaching files, scheduled runs, Live tab | yes | no |

Work in progress (tailoring, search) stops if you close the page. Finished work is saved.

## Move your data over
```bash
python3 jobagent.py export        # writes ~/jobagent-export.json, everything about you: keep it private
```
Then in the hosted page: **Profile → Import from my Mac**. Import again any time to bring in new jobs. If an application changed in both places, the newer one is kept. **Download a backup** saves everything in the same format.

## Build and publish
```bash
python3 hosted/build.py           # writes hosted/dist
```
Ask Claude to publish `hosted/dist` as an artifact with these capabilities:
```json
{"db": {}, "user": {}, "sample": {"webSearch": true}, "downloads": true, "speech": {}, "ui": {"claims": "all"},
 "mcp": {"servers": [{"server": "Gmail", "tools": ["search_threads", "get_thread"]}]}}
```
`hosted.js` answers the requests that `webapp/server.py` answers locally. Prompts, templates and styles come from the Python code at build time. `tests/test_hosted.py` checks that the few rules written twice still agree.

Fonts: EB Garamond, SIL Open Font License (`fonts/OFL.txt`).
