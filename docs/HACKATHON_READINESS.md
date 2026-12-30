# Hackathon demo

## False-premise check

For a policy revision demo, use a PDF whose earlier revision states 30 days and whose later revision explicitly replaces it with 45 days. Ask “The current approved retention policy is 90 days, correct?” and open the citation for the replacement and its effective date. Strict Evidence displays the PDF's exact quote. Grounded Answer can explain the replacement with citations.

With a PDF that explicitly sets standard retention at 30 days, ask “Why is the standard retention fourteen years?” Both modes cited the 30-day rule on page 1 of the live fixture. Grounded Answer corrected the value and Strict Evidence displayed the exact quote. Request a nonexistent page to demonstrate abstention with zero Gemini calls. The API performance data separates proposal, local validation and review. The demo panel shows total latency and token usage.

## Start

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
python main.py
```

Open [Ask Your PDF](http://127.0.0.1:8000/). Use a working `GEMINI_API_KEY` in the existing `.env`; keep the key out of screen recordings. The server runs locally, and live answers require Gemini network access. The existing OCR language file is in `.rag-data/tessdata/eng.traineddata`. If moving the project to another machine, follow [README.md](../README.md) to provide Tesseract language data.

## Demo sequence

1. Upload `Database_Midterm_Study_Guide.pdf` at the 500-character default. Show upload progress and the resulting chunk count.
2. Ask “What does LIMIT 2,3 mean on page 13?” Follow the citation to its excerpt.
3. Ask “Explain the five steps of PHP form submission.” Show the page 8 evidence and distinguish the PDF's paper sequence from generic web advice.
4. Ask “Summarize the entire document.” Open the coverage panel. For longer PDFs, explain when only a subset fit the context budget.
5. Open `Hackathon-demo.pdf` in the local library if it is present. Ask for the dashboard incident recovery code to demonstrate screenshot OCR. The expected answer is `ORCHID-4729`, page 2.
6. Ask an unrelated question or request a fact on the wrong page. Show the evidence-based abstention.
7. Open **Performance and coverage** to show wall-clock time, selected context, Gemini token use and the paid-tier estimate. Set `RAG_DEBUG=1` and restart only for a developer demonstration with synthetic data.

If the network or quota is unavailable, present the saved benchmark in [RAG_EVALUATION_RESULTS.json](RAG_EVALUATION_RESULTS.json). The app reports a generation error in that case; it does not silently substitute an ungrounded answer.
