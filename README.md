# Principle Pack

Lecture d'un deck de règles de pratique, validation d'un pack de principes, puis évaluation d'autres documents contre ce pack.

Depuis l'écran : déposer le PDF du deck, lire sa structure, ses définitions et ses principes. Chaque principe reçoit une lecture enrichie. Une figure reste une figure, avec une interprétation. Le relecteur accepte chaque principe ou le renvoie. Le pack n'est enregistré que lorsque tous sont acceptés. La bibliothèque permet de rouvrir un pack et de télécharger sa source. L'évaluation compare un ou plusieurs autres documents à un pack enregistré et produit un rapport.

## Lancer en local

Deux processus, depuis la racine du projet. L'environnement virtuel est le dossier `.venv`.

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

```powershell
.\.venv\Scripts\python.exe -m streamlit run ui/streamlit_app.py
```

L'écran est sur http://127.0.0.1:8501. Le backend répond sur http://127.0.0.1:8000.

La clé OpenRouter se place dans `.env` :

```
OPENROUTER_API_KEY=...
```

Elle sert à interpréter une figure, à réviser une lecture enrichie et à évaluer un document. Ne pas la committer.

## Fichiers du cours

- `samples/01.2 — Principle Pack — Input-Condition-Grading Rules.pdf` : le deck à lire.
- `samples/01.3 — Principle Pack — Input-Method Note.docx` : la note de méthode à évaluer.


## Tester

```powershell
.\.venv\Scripts\python.exe -m pytest
```


