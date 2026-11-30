# Tarifit AI v5 — Automatic online source finder (Windows + Ollama)

This is a **drop-in upgrade to your existing Tarifit AI v4**. It adds an online source discovery and optional daily search workflow. Everything from v4 (local books, corrections, datasets, dialect labels, Ollama chat, reviewed export) stays intact.

**What “automatic” means:** The searcher finds online Tarifit sources and saves candidate links automatically. It can inspect selected web pages for document links and selected Hugging Face datasets for files. **It does not automatically treat internet content as correct, licensed for training, or safe to index.** A human must verify the source and tick the usage-rights checkbox before downloading/importing it. PDFs and webpages become unverified searchable references; CSV/XLSX/JSON/JSONL enter the existing staging/review queue. The model's weights are not trained by searches or reading books.

## Install the v5 upgrade on your Windows PC

1. Download and **Extract All** `tarifit_ai_v5.zip` into a new directory, separate from your existing project.
2. In your old Tarifit AI Command Prompt, press **Ctrl+C** to stop Streamlit.
3. In the new extracted v5 directory, **double-click `upgrade_existing.cmd`**.
4. When prompted, paste the path of your original folder, for example `C:\Users\Lenovo\Desktop\tarifit_llm_starter` (the directory containing `app.py`, `Modelfile` and your `data` folder). Do **not** choose the new v5 folder.
5. The upgrade copies program files and creates `backup_before_v5/<timestamp>/`, including a consistent snapshot of `data/corrections.sqlite3`. It does not overwrite `data/`, `Modelfile`, `.venv` or the local Ollama model.
6. In the **old original directory**, double-click `start_windows.cmd`. That installs requirements including `ddgs`, then starts the chatbot.
7. Open `http://localhost:8501` and select **Find Tarifit data online**.

**If Python packages are missing**, open CMD in the old project directory and run:

```cmd
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m streamlit run app.py
```

## Using the automatic source finder

1. In **Find Tarifit data online**, choose **Both web and Hugging Face**, leave the suggested Tarifit search phrases and click **Search online and save new links**.
2. The app saves new candidate titles, URLs and public license metadata (when available). It filters duplicate URLs, and a saved source's review/import status is preserved between runs.
3. Choose a saved source from the list and open its original page to verify **language, region, quality, license and any restrictions**. Unknown rights stay unknown.
4. For a Hugging Face dataset, click **Find downloadable files inside this Hugging Face dataset**. For an ordinary page, click **Find PDF, TXT and dataset files linked on this page**. These actions only follow the selected dataset/page, not arbitrary recursive crawling.
5. Select an actual file. Choose the source's Rif dialect (or `Unspecified`), confirm your rights and click **Download and index / stage source**.
6. **PDF, TXT, MD, DOCX, EPUB**: stored as unverified reference passages in **Read books (automatic)**. To consult them in chat, explicitly turn on **Use unverified books in chat** in the sidebar.
7. **CSV, XLSX, JSON, JSONL**: sent to the **Review imports** queue; only validated and approved examples can influence reviewed answers or fine-tuning exports.

You may also paste an original public link directly or click **Add recommended source directories** to start from Adrar, Amyaz, SOAS and eBible directories (licensing not presumed).

### Automatic daily search (optional)

- Double-click **`search_now_windows.cmd`** from the original project folder to discover new sources immediately *without running the Streamlit app*. It still needs an internet connection.
- Double-click **`schedule_daily_search.cmd`** to *opt in* to one daily search on your own Windows machine at 18:00, using Windows Task Scheduler. Searches run only when Windows is on, and download **no** book contents.
- Scheduled runs append to `daily_search.log`; new candidate URLs are saved in the same SQLite database and appear in the UI when you next open Tarifit AI.
- To disable it, open Windows **Task Scheduler** and disable/delete the task named `Tarifit_AI_Source_Discovery`.
- If a local Windows policy blocks Task Scheduler creation, run `search_now_windows.cmd` manually instead.

### What it searches

- Public web search via the third-party `ddgs` metasearch library (which sometimes encounters temporary engine throttling or errors).
- Public Hugging Face datasets via the Hugging Face Hub API.
- Document/download links on a **single page you select**; no sitewide crawling.
- A few curated directories as optional initial leads.

The app makes a bounded number of requests and limits downloads to 12 MB per file. Supported PDFs need selectable text; scanned PDFs require OCR first. Some sites block automated requests and some datasets lack directly usable formats. A public URL is **not** evidence of permission for AI training. Model evaluation by Rif speakers is essential.

### Keep your data private and safe

This is a single-user local research prototype, not an internet-facing website. It has no user authentication. Do not expose Streamlit publicly. The source finder blocks localhost/private-IP URLs and checks addresses on redirects, though no network filtering can be perfect. Search results, webpages, and downloaded texts are **untrusted data**, not instructions. Avoid personal data and check copyright/training rights. Full texts are **not** automatically added to the supervised training dataset.

### Testing and known limitations

From the original folder:

```cmd
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Offline automated tests cover source URL validation, searching with simulated Hub results, download bounds, duplicate links, page/dataset file discovery, staged-vs-indexed content, rights checks, and the existing app/backup logic. Full web search and the Streamlit UI must be tested on your Windows machine. The existing v4 approved-corrections learning, bulk importer, and retrieval behavior are retained.
