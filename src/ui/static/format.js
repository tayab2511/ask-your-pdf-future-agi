const inlinePattern = /(`[^`]+?`|\*\*[^*]+?\*\*|\[[0-9]+(?:\s*,\s*[0-9]+)*\]|\\\([^\n]*?\\\)|\$[^$\n]+\$)/g;

function addInline(parent, text, sourceLink) {
  let start = 0;
  for (const match of text.matchAll(inlinePattern)) {
    parent.append(text.slice(start, match.index));
    const value = match[0];
    if (value.startsWith("[")) {
      const ids = value.slice(1, -1).split(",").map(Number);
      ids.forEach((id, index) => {
        if (index) parent.append(" ");
        parent.append(sourceLink(id) ?? `[${id}]`);
      });
    } else {
      const tag = value.startsWith("`") ? "code" : value.startsWith("**") ? "strong" : "span";
      const width = tag === "strong" || value.startsWith("\\(") ? 2 : 1;
      const node = document.createElement(tag);
      node.textContent = value.slice(width, -width);
      if (tag === "span") node.className = "math";
      parent.append(node);
    }
    start = match.index + value.length;
  }
  parent.append(text.slice(start));
}

export function renderAnswer(text, sourceLink) {
  const body = document.createElement("div");
  const lines = text.split(/\r?\n/);
  const row = line => line.trim().replace(/^\||\|$/g, "").split("|").map(cell => cell.trim());
  let index = 0;
  while (index < lines.length) {
    const line = lines[index++];
    if (!line.trim()) continue;
    if (/^\s*```/.test(line)) {
      const pre = document.createElement("pre");
      const code = document.createElement("code");
      const block = [];
      while (index < lines.length && !/^\s*```/.test(lines[index])) block.push(lines[index++]);
      index++;
      code.textContent = block.join("\n");
      pre.append(code);
      body.append(pre);
    } else if (line.includes("|") && /^\s*\|?\s*:?-{3,}/.test(lines[index] ?? "")) {
      index++;
      const table = document.createElement("table");
      const appendRow = (parent, cells, tag) => {
        const tr = document.createElement("tr");
        for (const cell of cells) {
          const td = document.createElement(tag);
          addInline(td, cell, sourceLink);
          tr.append(td);
        }
        parent.append(tr);
      };
      appendRow(table.createTHead(), row(line), "th");
      const data = table.createTBody();
      while (lines[index]?.includes("|")) appendRow(data, row(lines[index++]), "td");
      body.append(table);
    } else {
      const heading = /^#{1,6}\s+/.exec(line);
      const bullet = /^\s*(?:[-*]|\d+\.)\s+/.exec(line);
      if (bullet) {
        const list = document.createElement(/\d/.test(bullet[0]) ? "ol" : "ul");
        if (list.tagName === "OL") list.start = Number.parseInt(bullet[0], 10);
        let item = line;
        do {
          const li = document.createElement("li");
          addInline(li, item.replace(/^\s*(?:[-*]|\d+\.)\s+/, ""), sourceLink);
          list.append(li);
          item = lines[index];
          if (!/^\s*(?:[-*]|\d+\.)\s+/.test(item ?? "")) break;
          index++;
        } while (index <= lines.length);
        body.append(list);
      } else {
        const node = document.createElement(heading ? "h3" : "p");
        addInline(node, heading ? line.slice(heading[0].length) : line, sourceLink);
        body.append(node);
      }
    }
  }
  return body;
}
