import type { ClaimFieldState, FieldKey, FieldStatus, RequirementStatus } from "./claim-state";

export type ClaimPdfData = {
  reference: string;
  category: string;
  documentLabel: string;
  fields: Array<{ label: string; value: string; status: string; suggestion: string | null }>;
  requirements: Array<{ title: string; status: RequirementStatus }>;
};

const fieldStatusText: Record<FieldStatus, string> = {
  pending: "Pending",
  awaiting_confirmation: "Awaiting confirmation",
  confirmed: "Confirmed",
  needs_correction: "Needs correction",
  not_applicable: "Not applicable",
};

export function prepareClaimPdfData(input: {
  reference: string;
  category: string;
  fields: readonly (ClaimFieldState & { label: string })[];
  requiredFieldIds: readonly FieldKey[];
  requirements: readonly { title: string; status: RequirementStatus }[];
  reviewReady: boolean;
  demoFinalized: boolean;
}): ClaimPdfData {
  const documentLabel = !input.reviewReady
    ? "DRAFT - INCOMPLETE SAMPLE"
    : input.demoFinalized
      ? "DEMO REVIEWED - NOT SUBMITTED"
      : "DRAFT - SAMPLE, NOT SUBMITTED";

  return {
    reference: input.reference,
    category: input.category,
    documentLabel,
    fields: input.fields.map((field) => {
      const missing = input.requiredFieldIds.includes(field.id) && !field.value.trim() && field.status !== "not_applicable";
      return {
        label: field.label,
        value: field.value.trim() || (field.status === "not_applicable" ? "Not applicable" : "Not provided"),
        status: missing ? `Missing required - ${fieldStatusText[field.status]}` : fieldStatusText[field.status],
        suggestion: field.suggestion ? field.suggestion.value ?? "Not applicable" : null,
      };
    }),
    requirements: input.requirements.map(({ title, status }) => ({ title, status })),
  };
}

type PdfLine = { text: string; size: number; bold?: boolean; gapAfter?: number };

function wrapText(text: string, maxCharacters: number): string[] {
  const words = text.split(/\s+/);
  const lines: string[] = [];
  let line = "";
  for (const word of words) {
    if (word.length > maxCharacters) {
      if (line) lines.push(line);
      line = "";
      for (let offset = 0; offset < word.length; offset += maxCharacters) {
        const part = word.slice(offset, offset + maxCharacters);
        if (part.length === maxCharacters) lines.push(part);
        else line = part;
      }
      continue;
    }
    if (line && `${line} ${word}`.length > maxCharacters) {
      lines.push(line);
      line = word;
    } else {
      line = line ? `${line} ${word}` : word;
    }
  }
  if (line) lines.push(line);
  return lines.length ? lines : [""];
}

function documentLines(data: ClaimPdfData): PdfLine[] {
  const lines: PdfLine[] = [
    { text: "Insurance Claim Form", size: 19, bold: true, gapAfter: 6 },
    { text: data.documentLabel, size: 10, bold: true, gapAfter: 4 },
    { text: `Reference: ${data.reference}    Claim type: ${data.category}`, size: 10, gapAfter: 4 },
    { text: "Sample information only. This is not an official insurer form or submission receipt.", size: 9, gapAfter: 14 },
    { text: "Claim information", size: 13, bold: true, gapAfter: 8 },
  ];

  for (const field of data.fields) {
    lines.push(
      { text: field.label, size: 10, bold: true, gapAfter: 2 },
      { text: `Value: ${field.value}`, size: 10, gapAfter: 2 },
      { text: `Status: ${field.status}`, size: 9, gapAfter: 3 },
    );
    if (field.suggestion !== null) lines.push({ text: `Suggested value (not applied): ${field.suggestion}`, size: 9, gapAfter: 3 });
    lines.push({ text: "", size: 4, gapAfter: 6 });
  }

  lines.push({ text: "Requirements and documents", size: 13, bold: true, gapAfter: 8 });
  for (const requirement of data.requirements) {
    lines.push({ text: `${requirement.title}: ${requirement.status.replaceAll("_", " ")}`, size: 10, gapAfter: 5 });
  }
  lines.push(
    { text: "This sample PDF was generated in your browser. It does not submit or save a claim.", size: 9, gapAfter: 0 },
  );
  return lines;
}

const winAnsiSpecials: Record<string, number> = {
  "€": 0x80, "‚": 0x82, "ƒ": 0x83, "„": 0x84, "…": 0x85, "†": 0x86, "‡": 0x87,
  "ˆ": 0x88, "‰": 0x89, "Š": 0x8a, "‹": 0x8b, "Œ": 0x8c, "Ž": 0x8e, "‘": 0x91,
  "’": 0x92, "“": 0x93, "”": 0x94, "•": 0x95, "–": 0x96, "—": 0x97, "˜": 0x98,
  "™": 0x99, "š": 0x9a, "›": 0x9b, "œ": 0x9c, "ž": 0x9e, "Ÿ": 0x9f,
};

function pdfLiteral(value: string): string {
  let result = "(";
  for (const character of value) {
    const code = winAnsiSpecials[character] ?? character.codePointAt(0)!;
    const byte = code <= 0xff ? code : 0x3f;
    if (byte === 0x28 || byte === 0x29 || byte === 0x5c) result += `\\${String.fromCharCode(byte)}`;
    else if (byte < 0x20 || byte > 0x7e) result += `\\${byte.toString(8).padStart(3, "0")}`;
    else result += String.fromCharCode(byte);
  }
  return `${result})`;
}

function streamObject(content: string): string {
  return `<< /Length ${content.length} >>\nstream\n${content}\nendstream`;
}

export function generateClaimFormPdf(data: ClaimPdfData): Uint8Array {
  const rows = documentLines(data).flatMap((line) => {
    const maxCharacters = Math.floor(500 / (line.size * 0.53));
    return wrapText(line.text, maxCharacters).map((text, index, wrapped) => ({
      ...line,
      text,
      gapAfter: index === wrapped.length - 1 ? line.gapAfter ?? 0 : 0,
    }));
  });

  const pages: Array<Array<{ text: string; size: number; bold: boolean; y: number }>> = [[]];
  let y = 790;
  for (const row of rows) {
    const height = row.size * 1.35 + (row.gapAfter ?? 0);
    if (y - height < 48 && pages[pages.length - 1].length > 0) {
      pages.push([]);
      y = 790;
    }
    pages[pages.length - 1].push({ text: row.text, size: row.size, bold: row.bold ?? false, y });
    y -= height;
  }

  const objects = new Map<number, string>();
  const pageIds = pages.map((_, index) => 5 + index * 2);
  objects.set(1, "<< /Type /Catalog /Pages 2 0 R >>");
  objects.set(2, `<< /Type /Pages /Kids [${pageIds.map((id) => `${id} 0 R`).join(" ")}] /Count ${pages.length} >>`);
  objects.set(3, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>");
  objects.set(4, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>");

  pages.forEach((page, index) => {
    const pageId = pageIds[index];
    const contentId = pageId + 1;
    const pageHeader = index === 0 ? "" : `BT /F2 10 Tf 48 812 Td ${pdfLiteral(`Insurance Claim Form - ${data.reference} (continued)`)} Tj ET\n`;
    const textContent = page.map((line) =>
      `BT /${line.bold ? "F2" : "F1"} ${line.size} Tf 48 ${line.y} Td ${pdfLiteral(line.text)} Tj ET`,
    ).join("\n");
    const footer = `BT /F1 8 Tf 500 26 Td ${pdfLiteral(`Page ${index + 1} of ${pages.length}`)} Tj ET`;
    const content = `${pageHeader}${textContent}\n${footer}`;
    objects.set(pageId, `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents ${contentId} 0 R >>`);
    objects.set(contentId, streamObject(content));
  });

  const objectCount = Math.max(...objects.keys());
  let pdf = "%PDF-1.4\n";
  const offsets = new Array<number>(objectCount + 1).fill(0);
  for (let id = 1; id <= objectCount; id += 1) {
    const body = objects.get(id);
    if (!body) throw new Error(`Missing PDF object ${id}`);
    offsets[id] = pdf.length;
    pdf += `${id} 0 obj\n${body}\nendobj\n`;
  }
  const xrefOffset = pdf.length;
  pdf += `xref\n0 ${objectCount + 1}\n0000000000 65535 f \n`;
  for (let id = 1; id <= objectCount; id += 1) pdf += `${String(offsets[id]).padStart(10, "0")} 00000 n \n`;
  pdf += `trailer\n<< /Size ${objectCount + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF`;
  return new TextEncoder().encode(pdf);
}
