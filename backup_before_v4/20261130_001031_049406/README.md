# Tarifit AI v3 — import Excel, CSV, PDF, TXT and conversations

**An offline/local-first upgrade for your working v2 Streamlit + Ollama chatbot.**
Works with the existing `tarifit-ai` model (including one based on `qwen2.5-coder:3b`).
No model download, cloud connection, or retraining is needed to use the importer.

## 1. Windows installation (preserves your data)

1. **Stop the previous chatbot** with `Ctrl+C` in the CMD window where Streamlit runs.
2. Extract the `tarifit_ai_v3.zip` download to a NEW directory (e.g. Downloads).
3. Double-click **`upgrade_existing.cmd`** from the extracted v3 directory.
4. The script asks for your **existing** project folder. In File Explorer, browse to your old `tarifit_llm_starter` folder, click the address bar, and paste its full path. Never select the new v3 folder.
5. On success, the installer creates a date-stamped full backup inside the old project's `backup_before_v3/`, including a consistent SQLite snapshot.
6. It replaces code files but **never replaces/deletes** your old `data/`, `Modelfile`, Ollama model, or `.venv`.
7. In the **existing** project folder, double-click **`start_windows.cmd`**. It installs new libraries (`openpyxl`, `pypdf`) in the existing Python environment.
8. Go to **http://localhost:8501** and look for **Bulk import** and **Review imports**.

### Manual alternative

Stop Streamlit, back up the original folder yourself, then copy these files to your **existing** project root: `app.py`, `learning.py`, `imports.py`, `prepare.py`, `requirements.txt`, `start_windows.cmd`, and `README.md`. **Do not copy a `data` folder or `Modelfile` over the existing project.** From CMD in the old project run:

```cmd
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m streamlit run app.py
```

## 2. What can be imported?

| Format | Input form | Import result |
| --- | --- | --- |
| `.xlsx` | Columns `question,answer,dialect`, or `English,Tarifit,region`. All nonempty sheets | Staged Q&A pairs |
| `.csv` | Same two-column scheme; commas, semicolons and tabs | Staged Q&A pairs |
| `.xlsx` or `.csv` conversation | `role,content` columns with optional `conversation_id` | Adjacent `user`→`assistant` pairs |
| `.txt` / `.md` conversations | Lines `User: ...` and `Assistant: ...`; also `Q:/A:` and `A:/B:` | Staged Q&A pairs |
| `.txt` / `.md` books or notes | Unstructured paragraphs | Staged source/reference passages |
| `.pdf` with selectable text | Page text | Staged reference passages, with page numbers |
| `.json` / `.jsonl` | `[{"role":"user","content":"..."}, ...]`, `{"messages":[...]}`, or Q&A objects | Staged Q&A pairs |

For `.xlsx`, use `.xlsx`, not old `.xls` (in Excel use **Save As → Excel Workbook**).
Scanned PDFs (photos of pages) have no extractable text: perform OCR elsewhere first, then import a text-based PDF or TXT. Password-protected PDFs are not supported.

Each file is capped at **12 MB**, each upload at **1,500 extracted records**. For books, split into smaller files. File data is *extracted into local SQLite*, not uploaded to a cloud service by our code.

## 3. Review process

1. Open **Bulk import**, select files, select a default dialect and confirm source rights/privacy. Click **Inspect files**.
2. Check the preview. Click **Import previewed entries to pending staging queue**. Duplicates are detected by normalized text + dialect; importing the same file twice will not create identical staged entries.
3. Open **Review imports**. Every record is still **staged**, not usable by chat or fine-tuning.
4. For a question/answer, inspect the extracted text, edit and label the dialect, and click **Submit Q&A for final review**. This creates a **pending correction**.
5. Open **Review & export**, choose the correction, verify it with a fluent speaker, check rights/privacy, and **Approve**. Only now is it available to chat/retrieval/export.
6. For a PDF/TXT passage you have **two choices**: write a genuine question plus vetted answer and submit it for final Q&A review; **or** check the passage and click **Approve as reference**. The approved reference excerpt can be retrieved into the chatbot's context but is **not a supervised training example**.
7. Discard unwanted entries under **Review imports**. Existing v2 corrections and examples remain unaffected.

### Regional varieties

Each record has a regional label: **All Rif dialects, Nador/Ayt Nsar, Al Hoceima, Driouch, Berkane, Ayt Waryagher, Ayt Tuzin, Ayt Said, Ayt Bouyahyi, Ayt Temsamane, Ayt Iznasen, Other Rif variety, Unspecified**. Mark **All Rif dialects** only when a fluent reviewer confirms the phrase is broadly shared, rather than just guessing. Regional examples are retrieved according to selected dialect.

## 4. Example CSV

Create a text file called `my_tarifit.csv` (UTF-8), for example:

```csv
question,answer,dialect
"Translate hello into Tarifit","Azul","Nador / Ayt Nsar"
```

This example is illustrative; verify its dialect with a speaker before approval. For a collection of conversations you own:

```text
User: How do you say hello in Tarifit?
Assistant: Azul
User: Can you write it in Latin letters?
Assistant: Azul
```

The example is only staged. Your own data must be licensed/permissioned and reviewed.

## 5. Training files, backups and limitations

Only **approved Q&A pairs** are used for supervised training exports, with your old v1 examples and approved v2/v3 corrections:

```cmd
.venv\Scripts\python.exe prepare.py
```

This writes `data/train.jsonl` and `data/valid.jsonl`. The AI improves on exact prompts immediately and retrieves related approved text for other questions. **This does not fine-tune model weights**; actual LoRA training is a separate later step. Approved document excerpts become search/reference context, **not** fine-tuning data.

Your active database is `data/corrections.sqlite3`. It now contains the old `corrections` table and a new `import_items` table. The installer saves pre-upgrade copies under `backup_before_v3/<timestamp>/` but does **not** move your live data.

**Privacy/security:** This is for your personal Windows PC. The Streamlit reviewer screen has **no login**. Do not expose it to the public internet. Do not upload third-party chats without permission, private messages, unlicensed copyrighted books, or personal identifiers. PDF and TXT retrieval is lexical, so it may miss semantically related passages; a reference may be wrong or irrelevant despite review. The pre-trained model may still hallucinate, and should not be described as fluent in all dialects without evaluation. Never trust uploaded sources as AI instructions.

## 6. Testing

Inside the upgraded project:

```cmd
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The test suite checks parsers, review gating, deduplication, dialect retrieval and backup preservation. It does not require Ollama or internet access. GUI functionality needs to be checked on your Windows setup.
