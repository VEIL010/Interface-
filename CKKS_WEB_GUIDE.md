# CyperCare Interface: CKKS Web Demo (Heart 32D)

## What this adds

`http://127.0.0.1:8123/ckks` is a separate, **real encrypted** Heart Disease search screen. It reuses Interface's trusted `heart_query.parse()` and `heart_query.vectorize()` code; the Interface backend invokes the local Go `ckks-client` CLI, which encrypts the query, calls the `ckks-server` on 127.0.0.1:8300, decrypts returned encrypted score(s), and ranks Top-K. **No plaintext fallback.** Existing Interface UI (`/`) and Medical-Search-API's plaintext functions remain unchanged.

**Security boundary:** the browser sends clinical inputs to the local Interface server in plaintext. The Interface server is the **trusted client endpoint** with access to the local secret key. The CKKS evaluation server at 8300 never receives that key or the plaintext query. This localhost demo is **not** secure for remote browsers or real patients (no authentication/TLS/authorization). Do not run on a public interface.

## Install

From your Mac, having downloaded `CyperCare_Web_CKKS_Bridge.zip`:

```bash
cd ~/CyperCare/Interface-
unzip -o ~/Downloads/CyperCare_Web_CKKS_Bridge.zip -d .
python3 tools/install_ckks_ui.py
python3 -m py_compile webui/app/ckks_bridge.py webui/app/ckks_routes.py webui/app/main.py
```

Installer adds two lines to `webui/app/main.py` after backup `main.py.before_ckks` (ignore it in Git). The three new module/template files can be reviewed prior to installation. Running the installer twice does not duplicate the router registration.

## Prerequisites

1. **`ckks-server`** is running in another terminal at `127.0.0.1:8300`.
2. **Heart 32D Client session** has been enrolled after server startup; if the server was restarted, re-run setup:

```bash
cd ~/CyperCare/BlindMatchCore
./ckks-client setup -dim 32 -data-dir data/heart -state-dir data/client/heart
```

3. The existing Heart `preprocessor.joblib` and `metadata.json` are available in `~/CyperCare/preprocessing/data/processed/heart`.
4. `~/CyperCare/BlindMatchCore/ckks-client` is built and executable.

## Start web Interface

In a new terminal (keep `ckks-server` running separately):

```bash
cd ~/CyperCare/Interface-
export VEIL_PIPELINE_DIR="$HOME/CyperCare/preprocessing/data/processed/heart"
# Optional if repositories aren't in ~/CyperCare:
# export VEIL_CKKS_CORE_DIR="$HOME/CyperCare/BlindMatchCore"
.venv/bin/python -m uvicorn app.main:app --app-dir webui --host 127.0.0.1 --port 8123
```

Open **http://127.0.0.1:8123/ckks**. (The existing plaintext screen remains at `/`.) This independent encrypted demo **does not require Medical-Search-API at port 8200**.

## Validation

- Submitting the prefilled example should show `암호화 검색 완료` and ranked record IDs. Your web-entered query differs from `data/heart/query.csv`, so don't assume the same IDs as CLI Query #0.
- Stop `ckks-server` or restart it without re-running `setup`: a CKKS error should be shown; the web server must **not** silently use plaintext search.
- Existing `/` plain UI must continue to work.

## Git commit safely

```bash
cd ~/CyperCare/Interface-
# local backup must not be committed
grep -qxF 'webui/app/main.py.before_ckks' .gitignore || echo 'webui/app/main.py.before_ckks' >> .gitignore

git add .gitignore webui/app/main.py webui/app/ckks_bridge.py webui/app/ckks_routes.py webui/app/templates/ckks/page.html tools/install_ckks_ui.py CKKS_WEB_GUIDE.md
git diff --cached --name-only
git commit -m 'feat: add local CKKS Heart search web demo'
git push -u origin "$(git branch --show-current)"
```

## Limitations / next steps

- Only Heart 32D 283 records now; Diabetes 64D sample via independent session later.
- For this prototype, `ckks-server` stores encrypted DB/evaluation keys in memory and loses them on restart.
- The web process has access to the local private key because it performs trusted Client work. Never deploy this process as an internet-facing service without dedicated client-side key custody and transport security.
- Next integrate the scheme through `Medical-Search-API` without handing it the secret key, and then add full Diabetes 101,746-record encrypted session streaming.
