export async function request(url, options) {
  const response = await fetch(url, options);
  if (response.status === 401) window.location.assign("/login");
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = body.detail;
    const message = Array.isArray(detail) ? detail.map(item => item.msg).join(". ") : detail;
    throw new Error(message || "Request failed. Check the server and try again.");
  }
  return body;
}
