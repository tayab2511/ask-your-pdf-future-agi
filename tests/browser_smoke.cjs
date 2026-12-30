const assert = require("node:assert/strict");
const { chromium } = require(process.env.PLAYWRIGHT_CORE || "playwright-core");

(async () => {
  const browser = await chromium.launch({executablePath: process.env.BROWSER_EXECUTABLE, headless: true});
  try {
    const page = await browser.newPage({viewport: {width: 780, height: 900}});
    const base = process.env.RAG_BASE_URL || "http://127.0.0.1:8000";
    await page.goto(base);
    await page.locator("#pdf").setInputFiles(process.env.RAG_TEST_PDF);
    await Promise.all([page.waitForURL("**/ask?document=*"), page.getByRole("button", {name: "Index PDF"}).click()]);
    await page.locator("#prompt").fill("What is the incident recovery code shown in the dashboard?");
    await page.getByRole("button", {name: "Ask PDF"}).click();
    await page.locator(".answer").filter({hasText: "ORCHID-4729"}).first().waitFor({timeout: 65000});
    const citation = page.locator(".answer a[href^='#answer-']").first();
    const target = await citation.getAttribute("href");
    await citation.click();
    assert.equal(await page.locator(target).getAttribute("open"), "");
    await page.getByText("Performance and coverage").click();
    await page.getByText(/input.*output tokens/).waitFor();
    await page.reload();
    await page.locator("#documents option:checked").first().waitFor();
    assert.match(await page.locator("#document").innerText(), /Hackathon-demo/);
    const formatted = await page.evaluate(async () => {
      const {renderAnswer} = await import("/static/format.js");
      const node = renderAnswer("### Result\n\n| X | Y |\n| --- | --- |\n| a | b |\n\n"
        + "```js\n<script>window.ragInjected=true</script>\n```\n\n<img src=x onerror=alert(1)> $2+2$", () => null);
      document.body.append(node);
      return {table: !!node.querySelector("table"), code: !!node.querySelector("pre code"),
        math: node.querySelector(".math")?.textContent, hostile: !!node.querySelector("img,script")};
    });
    assert.deepEqual(formatted, {table:true, code:true, math:"2+2", hostile:false});
    console.log("Browser verified upload, OCR answer, clickable citation, token panel, reload, and safe rendering.");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
