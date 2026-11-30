# Tarifit AI v2 — all Rif dialects, corrections-based learning

This version upgrades your **existing** Streamlit + Ollama chatbot. It works with an already-created Ollama model called `tarifit-ai` (including one based on `qwen2.5-coder:3b`). You do **not** need to download or recreate the model.

## Upgrade your existing Windows project (recommended)

1. **Stop the old chatbot** in its Command Prompt window using `Ctrl+C`.
2. Extract `tarifit_ai_v2.zip` into a new temporary folder.
3. Double-click **`upgrade_existing.cmd`** inside the extracted folder.
4. In Windows File Explorer, open your **old** `tarifit_llm_starter` folder, click the address bar, copy the folder path, and paste it into the upgrade window. Press Enter.
5. When the script says `SUCCESS`, go to your **old** folder and double-click **`start_windows.cmd`**.
6. Open **http://localhost:8501** in the browser.

The upgrade script backs up the original program files to `backup_before_v2/`. It **does not replace or delete** `data/`, `Modelfile`, Ollama models, or `.venv`. If Windows security blocks the batch file, use the manual upgrade below.

### Manual upgrade (alternative)

Copy these six files from the v2 folder into the old `tarifit_llm_starter` folder, replacing existing versions when asked:

- `app.py`
- `learning.py`
- `prepare.py`
- `requirements.txt`
- `README.md`
- `start_windows.cmd`

**Leave the original `data/`, `Modelfile`, and `.venv` as they are.** Then run `start_windows.cmd` from the old folder.

### Starting the app from Command Prompt instead

Open Command Prompt in the old project folder and run:

```cmd
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m streamlit run app.py
```

Your usual Ollama desktop app/server must be running and contain the `tarifit-ai` model (`ollama list` to verify). The app connects to `http://127.0.0.1:11434/api/chat`.

## Correction workflow

1. **Chat** in any supported language. Every assistant reply has a **Correct this answer** button.
2. Write the corrected Tarifit response in Latin letters, set the applicable region (Nador / Ayt Nsar, Al Hoceima, Driouch, Berkane, Ayt Waryagher, Ayt Tuzin, Ayt Said, Ayt Bouyahyi, Ayt Temsamane, Ayt Iznasen, Other Rif variety, or All Rif dialects for genuinely shared forms), and confirm that you have permission to contribute it.
3. The correction is saved to `data/corrections.sqlite3` as **pending**, and is not used by the model.
4. Open **Review & export**, choose the pending correction, verify the wording with a speaker of the specific dialect, verify permission and privacy, optionally edit the answer or dialect, and click **Approve** (or Reject).
5. Approved corrections become active immediately. The chatbot directly returns approved answers for matching questions; for other prompts, it provides a small number of relevant approved examples as context to the model. If verified regional answers conflict, it shows labeled alternatives rather than pretending one expression is universal.
6. **Add an example** lets you submit new translations or sentences without first chatting.
7. Under **Review & export**, download all approved examples as JSONL.

**Important:** The chatbot does not fine-tune the underlying model automatically. This version does *retrieval from reviewed corrections*, providing a fast local improvement while you build enough high-quality data for future training.

## Prepare training data later

Run from the old project folder:

```cmd
.venv\Scripts\python.exe prepare.py
```

This combines your existing v1 `data/reviewed_examples.jsonl` (if any) with the **approved** records in `data/corrections.sqlite3`; pending and rejected records are excluded. It writes `data/train.jsonl` and `data/valid.jsonl`. Do not train on your hold-out evaluation questions. The included Colab helper from v1 is an optional experimental fine-tuning step and is not run by this app.

## Data and limitations

- New corrections are saved locally in SQLite; old approved JSONL is left untouched.
- Consent/permission is requested upon submission; a second reviewer must explicitly verify before approval. The software cannot prove a reviewer is a fluent speaker.
- Do not paste personal data, third-party WhatsApp chats without permission, or unlicensed copyrighted materials.
- All dialects are supported as **labels and a data-collection objective**, not as evidence that the pretrained model already speaks each dialect fluently.
- The reviewer page has **no authentication**. Keep this local; don't expose the Streamlit server publicly without adding authentication, rate-limiting, security and privacy controls.
- Existing approved v1 entries are trusted based on their previous `reviewed=true` and `consent=true` fields; review their accuracy and permissions before publication.
- A correction can teach an exact phrase immediately, but substantial generalization needs a much larger verified corpus and later fine-tuning.

## Test the project

From the project folder:

```cmd
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

No automatic sample corrections are injected into your training data.
