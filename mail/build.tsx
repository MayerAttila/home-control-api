import React from "react";
import { render, toPlainText } from "react-email";
import { writeFile } from "node:fs/promises";
import Recovery from "./emails/recovery";
const html = await render(
  <Recovery
    name="HC_USER_PLACEHOLDER"
    url="https://example.invalid/HC_RESET_LINK"
  />,
);
const text = toPlainText(html);
for (const value of [html, text]) {
  if (
    !value.includes("https://example.invalid/HC_RESET_LINK") ||
    !value.includes("HC_USER_PLACEHOLDER")
  )
    throw Error("Hiányzó mező");
}
await writeFile(
  "../recovery.json",
  JSON.stringify({ html, text }, null, 2) + "\n",
);
await writeFile("preview.html", await render(<Recovery />));
