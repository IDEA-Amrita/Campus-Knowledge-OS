import { request } from "@/lib/api";
import type { PaperQuestion } from "@/types/api";

/** Where text can lose something, the question is shown and copied as it was printed. */
export function needsPicture(question: PaperQuestion): boolean {
  return question.bbox !== null && (question.check_original || question.scanned || question.has_diagram);
}

/** The whole printed question as one picture, with what to do written above it. A long question has a piece on each page. */
export async function questionPicture(question: PaperQuestion, above: string): Promise<Blob> {
  const box = question.bbox;
  if (!box) throw new Error("The place of the question isn't known");
  const pieces = await Promise.all(
    [{ ...box, page: question.page_number }, ...box.rest].map(async ({ page, x0, y0, x1, y1 }) => {
      const response = await request(`/documents/${question.document_id}/page/${page}?scale=3&bbox=${[x0, y0, x1, y1].join(",")}`);
      return createImageBitmap(await response.blob());
    }),
  );
  const canvas = document.createElement("canvas");
  const width = Math.max(...pieces.map((piece) => piece.width));
  const size = Math.max(24, Math.round(width / 45));
  const space = size * 3;
  canvas.width = width;
  canvas.height = space + pieces.reduce((sum, piece) => sum + piece.height, 0);
  const pen = canvas.getContext("2d");
  if (!pen) throw new Error("This browser can't draw the picture");
  pen.fillStyle = "white";
  pen.fillRect(0, 0, canvas.width, canvas.height);
  pen.fillStyle = "black";
  pen.font = `${size}px sans-serif`;
  pen.fillText(above, size, size * 2, width - 2 * size);
  let top = space;
  for (const piece of pieces) {
    pen.drawImage(piece, 0, top);
    top += piece.height;
  }
  return new Promise((done, failed) =>
    canvas.toBlob((blob) => (blob ? done(blob) : failed(new Error("The picture couldn't be made"))), "image/png"),
  );
}
