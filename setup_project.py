#!/usr/bin/env python3
"""One-command setup for the bakery project (Windows, Mac, Linux).

    python setup_project.py

Steps (each can be skipped with a flag, see --help):
  1. Python: create .venv, install requirements, run the forecast and tests.
  2. Frontend: ask for the Supabase Project URL and publishable key, write src/web/js/config.js.
  3. Backend: create the database tables with the Supabase CLI (needs Node.js 20+).
     Without Node.js it tells you to paste supabase/setup_all.sql into the SQL Editor instead.
  4. Start a local server and open the site.

Never paste the service-role or secret key: the script refuses it.
"""
import argparse, base64, json, os, re, shutil, subprocess, sys, time, venv, webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_JS = ROOT / "src" / "web" / "js" / "config.js"
ENV_FILE = ROOT / ".env"
WIN = os.name == "nt"


def say(msg):  print(f"\n==> {msg}")
def ok(msg):   print(f"    OK  {msg}")
def warn(msg): print(f"    !!  {msg}")


def run(cmd, **kw):
    print("    $ " + " ".join(str(c) for c in cmd))
    return subprocess.run(cmd, cwd=ROOT, shell=WIN and cmd[0] in ("npm", "npx"), **kw)


# ---------- 1. Python ----------
def setup_python():
    say("Python: virtual environment and packages")
    vdir = ROOT / ".venv"
    if not vdir.exists():
        venv.create(vdir, with_pip=True)
    py = vdir / ("Scripts/python.exe" if WIN else "bin/python")
    run([py, "-m", "pip", "install", "-q", "--upgrade", "pip"])
    if run([py, "-m", "pip", "install", "-q", "-r", "requirements.txt", "pytest"]).returncode:
        warn("pip install failed; fix the error above and run again"); sys.exit(1)
    ok("packages installed")

    say("Forecast: sample data, backtest, next 4 weeks, figures, tests")
    for script in ("src/make_synthetic_data.py", "src/run_forecast.py", "src/plot_figures.py"):
        if run([py, script]).returncode:
            warn(f"{script} failed"); sys.exit(1)
    run([py, "-m", "pytest", "-q", "tests"])
    ok("results in reports/output/ (forecast.csv is the main one)")


# ---------- 2. Frontend config ----------
def check_key(key):
    if key.startswith("sb_secret_"):
        return "that is a SECRET key. Use the publishable key (sb_publishable_...) or the anon key."
    if key.startswith("sb_publishable_"):
        return None
    parts = key.split(".")
    if len(parts) == 3:
        try:
            payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        except Exception:
            return "the key does not look valid."
        if payload.get("role") == "service_role":
            return "that is the SERVICE-ROLE key. Never put it in the website. Use the anon key."
        return None
    return "the key does not look like a Supabase publishable or anon key."


def setup_frontend(url, key):
    say("Frontend: connect the website to Supabase")
    print("    Supabase > your project > Settings > API (or Connect).")
    url = (url or input("    Project URL (https://xxxx.supabase.co): ")).strip().rstrip("/")
    m = re.fullmatch(r"https://([a-z0-9]{15,30})\.supabase\.co", url)
    if not m:
        warn("URL must look like https://abcdefghijklmnopqrst.supabase.co"); sys.exit(1)
    key = (key or input("    Publishable / anon key: ")).strip()
    problem = check_key(key)
    if problem:
        warn(problem); sys.exit(1)

    text = CONFIG_JS.read_text(encoding="utf-8")
    text = re.sub(r"supabaseUrl:\s*'[^']*'", f"supabaseUrl: '{url}'", text, count=1)
    text = re.sub(r"supabaseKey:\s*'[^']*'", f"supabaseKey: '{key}'", text, count=1)
    CONFIG_JS.write_text(text, encoding="utf-8")
    ok("wrote src/web/js/config.js (the site now uses the real database)")

    ref = m.group(1)
    lines = ENV_FILE.read_text().splitlines() if ENV_FILE.exists() else \
        (ROOT / ".env.example").read_text().splitlines()
    lines = [l for l in lines if not l.startswith("SUPABASE_PROJECT_REF=")]
    lines.insert(1, f"SUPABASE_PROJECT_REF={ref}")
    ENV_FILE.write_text("\n".join(lines) + "\n")
    ok(f"wrote .env (project ref {ref}; .env is git-ignored)")
    return ref


# ---------- 3. Backend ----------
def setup_backend(ref):
    say("Backend: create the database tables")
    if not shutil.which("npx"):
        warn("Node.js not found, so do this by hand (2 minutes):")
        print("    Supabase > SQL Editor > New query > paste all of supabase/setup_all.sql > Run")
        return
    if run(["npm", "install", "--no-fund", "--no-audit"]).returncode:
        warn("npm install failed; use the SQL Editor route: paste supabase/setup_all.sql"); return
    print("    A browser may open to log in to Supabase, and link asks for your DATABASE password")
    print("    (Supabase > Settings > Database; reset it there if you don't know it).")
    steps = [["npx", "supabase", "login"],
             ["npx", "supabase", "link", "--project-ref", ref],
             ["npx", "supabase", "db", "push"]]
    for cmd in steps:
        if run(cmd).returncode:
            warn("that step failed. Fallback: Supabase > SQL Editor > paste supabase/setup_all.sql > Run")
            return
    ok("tables, security rules and order checks created")


def admin_steps():
    say("Admin portal: one manual step")
    print("    1. Supabase > Authentication > Users > Add user (the owner's email and password)")
    print("    2. Copy that user's ID, then in SQL Editor run:")
    print("       insert into public.admins (user_id) values ('PASTE-USER-ID');")
    print("    3. Open /src/web/admin.html and log in; it asks you to set up an authenticator app.")


# ---------- 4. Serve ----------
def serve(port):
    say(f"Starting the site on http://localhost:{port}  (Ctrl+C to stop)")
    proc = subprocess.Popen([sys.executable, "-m", "http.server", str(port)], cwd=ROOT)
    time.sleep(1)
    webbrowser.open(f"http://localhost:{port}/src/web/index.html")
    print(f"    Bakery site:   http://localhost:{port}/src/web/index.html")
    print(f"    Project page:  http://localhost:{port}/")
    print(f"    Admin portal:  http://localhost:{port}/src/web/admin.html")
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()


def main():
    ap = argparse.ArgumentParser(description="Set up the bakery project.")
    ap.add_argument("--url", help="Supabase Project URL")
    ap.add_argument("--key", help="Supabase publishable / anon key")
    ap.add_argument("--demo", action="store_true", help="skip Supabase; site runs in demo mode")
    ap.add_argument("--skip-python", action="store_true", help="skip the forecast setup")
    ap.add_argument("--skip-db", action="store_true", help="don't create tables (already done)")
    ap.add_argument("--no-serve", action="store_true", help="don't start the local server")
    ap.add_argument("--port", type=int, default=8080)
    a = ap.parse_args()

    if sys.version_info < (3, 10):
        warn("Python 3.10 or newer is needed"); sys.exit(1)
    if not a.skip_python:
        setup_python()
    if not a.demo:
        ref = setup_frontend(a.url, a.key)
        if not a.skip_db:
            setup_backend(ref)
        admin_steps()
    else:
        say("Demo mode: no database; orders are saved in your browser")
    if not a.no_serve:
        serve(a.port)
    say("Done")


if __name__ == "__main__":
    main()
