const form = document.querySelector("#upload");
const status = form.querySelector(".status");
const button = form.querySelector("button");
const resume = document.querySelector("#resume");
const lastDocument = localStorage.getItem("lastPdf");
const progress = document.querySelector("#progress");

if (lastDocument) {
  resume.href = `/ask?document=${encodeURIComponent(lastDocument)}`;
  resume.hidden = false;
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  button.disabled = true;
  status.textContent = "Uploading PDF…";
  progress.hidden = false;
  progress.removeAttribute("value");
  try {
    const doc = await upload(new FormData(form));
    localStorage.setItem("lastPdf", doc.id);
    location.assign(`/ask?document=${encodeURIComponent(doc.id)}`);
  } catch (error) {
    status.textContent = error.message;
    progress.hidden = true;
    button.disabled = false;
  }
});

function upload(data) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/documents");
    xhr.responseType = "json";
    xhr.upload.onprogress = event => {
      if (event.lengthComputable) progress.value = event.loaded / event.total * 100;
    };
    xhr.upload.onload = () => {
      progress.removeAttribute("value");
      status.textContent = "Reading pages, extracting text and indexing evidence…";
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300 && xhr.response?.id) resolve(xhr.response);
      else {
        const detail = xhr.response?.detail;
        reject(new Error(Array.isArray(detail) ? detail.map(item => item.msg).join(". ")
          : detail || "Upload failed."));
      }
    };
    xhr.onerror = () => reject(new Error("Could not reach the local RAG server."));
    xhr.send(data);
  });
}
