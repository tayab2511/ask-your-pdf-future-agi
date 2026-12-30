import { request } from "./api.js";
import { renderAnswer } from "./format.js";

let id = new URLSearchParams(location.search).get("document");
const form = document.querySelector("#question");
const button = form.querySelector("button");
const prompt = form.querySelector("textarea");
const status = form.querySelector(".status");
const documentLabel = document.querySelector("#document");
const answers = document.querySelector("#answers");
const select = document.querySelector("#documents");
const remove = document.querySelector("#remove");
let responseCount = 0;

try {
  const documents = await request("/api/documents");
  const current = documents.find(pdf => pdf.id === id);
  if (!id && documents.length) id = documents[0].id;
  for (const pdf of documents) {
    const option = element("option", `${pdf.filename} · ${pdf.page_count} pages`);
    option.value = pdf.id;
    option.selected = pdf.id === id;
    select.append(option);
  }
  document.querySelector("#library").hidden = !documents.length;
  remove.hidden = !id || !documents.some(pdf => pdf.id === id);
  button.disabled = !select.selectedOptions.length;
  documentLabel.textContent = current ? `${current.filename} · ${current.chunk_count} chunks`
    : documents.length ? "Select a PDF to ask questions." : "Upload a PDF before asking a question.";
} catch (error) {
  documentLabel.textContent = error.message;
}

select.addEventListener("change", () => {
  button.disabled = !select.selectedOptions.length;
  remove.hidden = select.selectedOptions.length !== 1;
});

remove.addEventListener("click", async () => {
  const selected = select.selectedOptions[0];
  if (!selected || !confirm(`Remove "${selected.textContent}" from this local library?`)) return;
  try {
    await request(`/api/documents/${encodeURIComponent(selected.value)}`, {method: "DELETE"});
    if (localStorage.getItem("lastPdf") === selected.value) localStorage.removeItem("lastPdf");
    location.assign("/ask");
  } catch (error) {
    status.textContent = error.message;
  }
});

form.addEventListener("submit", async event => {
  event.preventDefault();
  const question = prompt.value.trim();
  if (button.disabled || !question) return;

  const selected = Array.from(select.selectedOptions, option => option.value);
  if (!selected.length || selected.length > 4) {
    status.textContent = "Select between one and four PDFs.";
    return;
  }
  const [primary, ...additional_document_ids] = selected;
  button.disabled = select.disabled = remove.disabled = true;
  status.textContent = "Searching your PDF and generating an answer…";
  try {
    const result = await request(`/api/documents/${encodeURIComponent(primary)}/questions`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({question, additional_document_ids, mode: form.elements.mode.value})
    });
    const article = document.createElement("article");
    article.className = "panel answer";
    const sourceNodes = new Map();
    const prefix = `answer-${++responseCount}-source-`;
    for (const source of result.sources) {
      const details = document.createElement("details");
      details.id = prefix + source.id;
      details.append(element("summary", `[${source.id}] ${source.document_name ? source.document_name + " · " : ""}PDF page ${source.page}`),
        element("p", source.excerpt));
      sourceNodes.set(source.id, details);
    }
    article.append(element("h2", question));
    const sourceLink = id => {
      const details = sourceNodes.get(id);
      if (!details) return null;
      const link = element("a", `[${id}]`);
      link.href = "#" + details.id;
      link.addEventListener("click", () => { details.open = true; });
      return link;
    };
    if (result.mode === "grounded") {
      article.append(renderAnswer(result.answer, sourceLink));
    }
    if (result.evidence_quotes?.length) {
      const evidence = result.mode === "grounded" ? document.createElement("details") : article;
      evidence.append(element(result.mode === "grounded" ? "summary" : "p", "Verbatim PDF evidence"));
      for (const item of result.evidence_quotes) {
        evidence.append(element("blockquote", item.quote), sourceLink(item.source_id));
      }
      if (evidence !== article) article.append(evidence);
    } else if (result.mode !== "grounded") {
      article.append(element("p", result.answer));
    }
    article.append(...sourceNodes.values());
    if (result.performance && result.coverage) {
      const panel = document.createElement("details");
      const p = result.performance;
      panel.append(element("summary", "Performance and coverage"), element("p", [
        `${p.query_type} · ${p.total_ms} ms · ${p.model_calls} Gemini call(s)`,
        `${p.final_chunks} passages · ${result.coverage.pages_reviewed}/${result.coverage.pages_total} PDF pages reviewed`,
        p.input_tokens === undefined ? "" : `${p.input_tokens} input · ${p.output_tokens} output tokens`,
        p.estimated_paid_usd === undefined ? "" : `Estimated standard paid cost $${p.estimated_paid_usd.toFixed(6)}`,
      ].filter(Boolean).join("\n")));
      if (p.queries) panel.append(element("pre", JSON.stringify({queries: p.queries, retrieval: p.retrieval}, null, 2)));
      article.append(panel);
    }
    answers.prepend(article);
    prompt.value = "";
    status.textContent = "";
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = select.disabled = remove.disabled = false;
  }
});

function element(tag, content) {
  const node = document.createElement(tag);
  node.textContent = content;
  return node;
}
