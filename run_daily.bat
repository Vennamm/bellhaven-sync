@echo off
REM Daily Bellhaven sync: snapshot CRM, scrape website, build review proposals.
REM Nothing is written to the CRM here; changes happen only on Approve in app.py.
REM Needs CRM_KEY set as a user environment variable (setx CRM_KEY "...").
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python pull.py   >> data\daily.log 2>&1 || exit /b 1
python scrape.py >> data\daily.log 2>&1 || exit /b 1
python match.py  >> data\daily.log 2>&1 || exit /b 1
echo %date% %time% daily run OK >> data\daily.log