# bellhaven-sync

Bellhaven CRM sync
Setup: python -m venv .venv, then pip install -r requirements.txt, then set CRM_KEY=<your key>
Daily run: run_daily.bat (or crontab.txt) runs pull.py, scrape.py and match.py, producing data/proposals.json
Review: python -m streamlit run app.py, then approve or reject. Only approvals write to the CRM.
