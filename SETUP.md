# Setup guide

Everything needed to run each part of the project: the environment variables, where each file lives, and the order to set things up. No real values appear here. Keys, passwords and partner data never go in this repository.

## 1 · Environment variables and secrets

| Name | Used by | Where you set it | Required? | Notes |
|---|---|---|---|---|
| `SUPABASE_PROJECT_REF` | Supabase CLI (`npm run db:push`) | `.env` (copy of `.env.example`, git-ignored) | Yes, for a real backend | The short id in your project URL: `https://<ref>.supabase.co` |
| `RESEND_API_KEY` | Email function `supabase/functions/respond` | Supabase secret: `npx supabase secrets set RESEND_API_KEY=...` | Only for emails | Secret. Never in a file that is committed |
| `EMAIL_FROM` | Email function | Supabase secret | Only for emails | Sender address on a domain verified in Resend |
| `OWNER_EMAIL` | Email function | Supabase secret | Only for emails | Gets new-order alerts; also the reply-to address |
| `OWNER_WHATSAPP` | Email function | Supabase secret | Optional | Number for the WhatsApp link in alerts, digits only with country code |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | Email function | Set automatically by Supabase | Nothing to do | Injected into every edge function |

Set all email secrets at once from `.env`:

```bash
npx supabase secrets set --env-file .env
```

### Browser settings (not secret)

| Setting | File | What goes there |
|---|---|---|
| `supabaseUrl` | `src/web/js/config.js` | `https://<ref>.supabase.co` (Supabase → Settings → API) |
| `supabaseKey` | `src/web/js/config.js` | The **publishable** (anon) key only. It is safe in the browser because Row Level Security locks the tables. **Never** put the service-role key here. |

With the placeholders left in, the site runs in demo mode and needs no backend.

### Forecast settings (Python)

| File | Committed? | What it holds |
|---|---|---|
| `config/settings.example.json` | Yes | Settings for the synthetic data, generic names only |
| `data/settings.json` | **No** (git-ignored) | Your copy for real data: `data_dir`, `file_pattern`, `date_format`, `columns`, item lists, `planned_closures`, `planned_open`, `event_multipliers`, `inventory_name_map`, `drink_splits` |
| `data/<your files>.csv` | **No** (git-ignored) | Real POS exports |

Run with real data: `python src/run_forecast.py --settings data/settings.json`

## 2 · File locations

| Part | Location | Run it |
|---|---|---|
| Project page | `index.html`, figures in `docs/figures/` and `reports/figures/` | `python3 -m http.server 8080` → http://localhost:8080 |
| Forecast | `src/forecasting/` (config, data_prep, model, evaluation, holidays, export), `src/run_forecast.py` | see section 3 |
| Synthetic data | `src/make_synthetic_data.py` → `data/synthetic/sample_sales.csv` | `python src/make_synthetic_data.py` |
| Figures | `src/plot_figures.py` → `reports/figures/` | `python src/plot_figures.py` |
| Forecast outputs | `reports/output/` (git-ignored): `forecast.csv`, `holiday_plan.csv`, `inventory_forecast.csv`, `inventory_name_map.csv`, `accuracy.csv`, `coverage.csv`, `out_of_sample*.csv` | created by `run_forecast.py` |
| Tests | `tests/test_holidays.py` | `python -m pytest tests` |
| Ordering website | `src/web/` (pages), `src/web/js/` (`config.js`, `app.js`, `builder.js`, `admin.js`, `demo-backend.js`, ...) | http://localhost:8080/src/web/ |
| Admin portal | `src/web/admin.html` (rename to a hard-to-guess name before deploying) | needs a real backend and an owner login |
| Database | `supabase/migrations/0001_init.sql` … `0006_public_availability.sql` | `npm run db:push` |
| Email function | `supabase/functions/respond/index.ts` | `npm run fn:deploy` |
| Data foundation | README section 2.1, `reports/figures/data_flow.png` | — |
| Inventory framework | README section 4.2, `docs/figures/inventory-pipeline.svg` | code pending |
| Scanner | `src/barcode_reader/` | code pending |

## 3 · Setup, step by step

**Forecast (Python 3.10+)**

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python src/make_synthetic_data.py
python src/run_forecast.py                          # walk-forward test + next 4 weeks
python src/run_forecast.py --live                   # next weeks only, holidays applied
python src/run_forecast.py --study-end 2025-08-18   # out-of-sample test
python src/plot_figures.py
python -m pytest tests
```

**Website with a real backend (Node.js 20+)**

1. Create a free Supabase project. Copy `.env.example` to `.env` and fill in `SUPABASE_PROJECT_REF`.
2. `npm install`, then `npx supabase link --project-ref <ref>` and `npm run db:push`.
3. Put the project URL and publishable key in `src/web/js/config.js`.
4. Supabase → Authentication: create the owner user. In the SQL editor, add its user id to `public.admins`. The portal asks for an authenticator app on first login.
5. Email (optional): fill the email values in `.env`, run `npx supabase secrets set --env-file .env`, then `npm run fn:deploy`.
6. Time zone: `America/New_York` in `0001_init.sql` and `0003_catalog.sql`. Change it if needed.
7. Rename `src/web/admin.html` before deploying, and keep the new name out of public places.

## 4 · What is still missing

**Decisions (team and partner)**
- [ ] The partner's written approval before the repository and project page stay public. Until then, keep the repository private.
- [ ] Pick one backtest for the repo, poster and slides: 14 starting weeks at 4 weeks ahead (items 36.9%), or the 54-week walk-forward test (items 38.8%).
- [ ] Confirm the wording in Acknowledgments.
- [ ] Out-of-sample and ordering-level results on real sales: add them only after partner approval.

**Pieces still to come**
- [ ] Scanner code (`src/barcode_reader/`): pull request from the Inventory Capture owner.
- [ ] Inventory framework code (section 4.2).
- [ ] Cleaned forecasting notebook in `notebooks/`: outputs cleared, synthetic data only.
- [ ] Owners and final text for sections 1 (Problem), 5 (Results) and 6 (Limitations and next steps).
- [ ] Dashboard (section 4.3), with synthetic or approved data.
- [ ] Poster: apply the forecasting content changes.

**Course process**
- [ ] A teammate review before merging each pull request.
- [ ] Add the remaining teammates and the instructor as collaborators.
- [ ] Disclosure Plan, storyboard and weekly plan slides; post the repository link where the course asks.
