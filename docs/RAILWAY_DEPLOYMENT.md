# Railway deployment

**Project** Ask Your PDF · **Environment** production · **Service** ask-your-pdf  
**Public URL** [Ask Your PDF](https://ask-your-pdf-production-7b754cc8.up.railway.app/)  
**Volume** ask-your-pdf-data, 500 MB, mounted at `/data`.

One Linux container serves the existing HTML frontend and FastAPI API. Railway terminates HTTPS and routes to the injected `PORT`. The application uses exact HTTPS origins derived from the configured hostnames and ignores client forwarding headers. `/api/health` is unauthenticated and also accepts Railway’s dedicated health-check host. It checks that the server started, with no Gemini request. Check upload, OCR, embedding and LLM behavior separately.

The Docker image contains checksum-verified MiniLM and tokenizer assets at `/opt/rag-model`. The English Tesseract data is installed by Debian. The entrypoint prepares the mounted application subdirectory and drops from root to UID 10001. The volume contains session counters and per-session FAISS bundles at `/data/rag`. No local documents or indexes were migrated. The app starts on `127.0.0.1:8000` under local `python main.py`.

## Updating

1. Make and test changes locally. Run `python -m unittest discover -s tests` and `python tests/final_evaluate.py .rag-data/local.json` in the project virtual environment.
2. If adopting Git later, commit the source and review tracked paths before pushing to an authorized private remote. This workspace had no Git repository configured.
3. From the workspace root, stage only the runtime source and upload to the dedicated service.

   ```powershell
   $stage = python scripts/stage_railway.py
   railway up "$stage" --path-as-root --project 9ab825ff-3d75-4993-ad0c-fe81a6068732 --environment production --service ask-your-pdf
   ```

4. Check the deployment dashboard and `railway logs --service ask-your-pdf`. Review deployment status, then run the synthetic smoke check against HTTPS. Use `railway config plan` before changing `.railway/railway.ts`. Install the Railway TypeScript SDK locally with `npm install --no-save --no-package-lock railway` if needed.
5. Roll back to a previous healthy deployment from Railway’s deployment list. Leave the volume attached during updates and rollbacks.

## Variables and operations

- Set `RAG_DEMO_PASSWORD`, `RAG_SESSION_SECRET` and `GEMINI_API_KEY` through Railway Variables or CLI stdin. Never put their values in the source bundle. Rotate the demo password by replacing the variable and redeploying. Password or signing-key rotation invalidates old sessions.
- `GEMINI_MODEL` selects the Gemini model. `RAG_ALLOWED_HOSTS` adds exact HTTPS hosts to the Railway-generated domain. `RAG_ENV=cloud`, `RAG_STORAGE_DIR=/data/rag` and `RAILWAY_RUN_UID=0` support cloud startup and volume initialization. Cloud mode turns off debug context logs.
- Adjust cloud limits in Variables using [.env.example](../.env.example). The question schema has an absolute 1,000-character ceiling. Start with one upload and two question jobs at a time. The deployed project uses 80 question requests per UTC day across all sessions and 30 per session.
- Inspect usage in the project dashboard, or use `railway metrics` and `railway usage projects`. To stop serving after the event, remove the running deployment in the service dashboard and keep the volume. Redeploy when needed. Deleting the project or volume is a separate action and can remove stored documents.
- If startup fails, verify the volume mount, selected domain, and required variables. For missing OCR evidence, check the PDF’s text quality, page count and OCR limits. A Gemini quota message means the provider rejected the request. Verify that key’s quotas in Google AI Studio.

## Cost

Railway meters RAM at $10/GB-month, CPU at $20/vCPU-month, volume use at $0.15/GB-month and egress at $0.05/GB. Hobby is $5/month with $5 of included usage. No plan upgrade or workspace-wide usage-limit change was made. For illustration, averaging 0.25 GB of RAM and 0.05 vCPU with 0.05 GB stored gives about **$3.51/month** of metered resources before network traffic or subscription minimums. A one-day demo at that average uses about **$0.12** of metered resources. Replace these assumptions with actual Railway metrics. Gemini charges are separate. [Railway pricing](https://docs.railway.com/pricing) · [Usage controls](https://docs.railway.com/pricing/cost-control)

## Files changed

- Deployment and source exclusions — `Dockerfile`, `docker-entrypoint.sh`, `.dockerignore`, `.railwayignore`, `.gitignore`, `.env.example`, `.railway/railway.ts`, `scripts/stage_railway.py`.
- Application — `main.py`, `app/demo.py`, `app/api/routes.py`, `src/core/config.py`, `src/core/store.py`, `src/core/agent.py`, `src/core/embeddings.py`, `src/core/gemini.py`, `src/utills/model_files.py`, `src/utills/pdf.py`, `src/utills/pdf_worker.py`.
- UI and tests — `src/ui/login.html`, `src/ui/static/login.js`, `src/ui/static/api.js`, `tests/test_demo_deployment.py`, `tests/smoke_railway.py`.
- Documentation — this guide, `RAILWAY_SECURITY_REPORT.md` and `RAILWAY_TEST_RESULTS.md`.
