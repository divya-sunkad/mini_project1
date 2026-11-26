# Engine 3 - Logic & Rule (Python FastAPI)
Owner pushes backend changes daily.

## Run
    pip install -r requirements.txt
    # Windows (PowerShell):
    $env:DB_HOST="localhost"; $env:DB_USER="root"; $env:DB_PASSWORD="yourpassword"
    uvicorn main:app --host 0.0.0.0 --port 8000 --reload

- `--host 0.0.0.0` lets the Engine 2 laptop reach you at `http://<your-IP>:8000`.
- Set `DB_HOST` to the Engine 1 laptop's IP if the database is on their machine (use user `team05`).
- API docs: http://localhost:8000/docs

## Files
- `logic.py`  - pure rules (percentage, shortage, message, USN, date). No DB needed.
- `main.py`   - API endpoints + validations + audit trail.
