import { MarkdownIt } from "react-native-markdown-display";
import { splitMarkdownBlocks } from "../markdownBlocks";

const md = MarkdownIt({ typographer: true });

/** Texte d'un document, sans les sauts de ligne de séparation. */
const words = (text: string) => text.split(/\s+/).filter(Boolean).join(" ");

describe("splitMarkdownBlocks", () => {
  it("returns nothing for an empty document", () => {
    expect(splitMarkdownBlocks("", md)).toEqual([]);
    expect(splitMarkdownBlocks("  \n\n ", md)).toEqual([]);
  });

  it("keeps the whole text, in order", () => {
    const doc = [
      "# Résumé",
      "",
      "Premier paragraphe.",
      "",
      "- point **un**",
      "- point deux",
      "",
      "## Analyse",
      "",
      "| A | B |",
      "|---|---|",
      "| 1 | 2 |",
      "",
      "```",
      "code",
      "```",
      "",
      "> citation",
    ].join("\n");

    const chunks = splitMarkdownBlocks(doc, md, 10);

    expect(words(chunks.join("\n\n"))).toBe(words(doc));
  });

  it("never cuts a list, a table or a code block", () => {
    const list = Array.from({ length: 30 }, (_, i) => `- élément ${i}`).join(
      "\n",
    );
    const doc = `Intro.\n\n${list}\n\nFin.`;

    const chunks = splitMarkdownBlocks(doc, md, 50);

    expect(chunks).toContain(list);
  });

  it("keeps a heading with the block that follows it", () => {
    const doc = [
      "Paragraphe un assez long pour remplir le morceau.",
      "",
      "## Titre",
      "",
      "Paragraphe deux.",
    ].join("\n");

    const chunks = splitMarkdownBlocks(doc, md, 40);

    expect(chunks).toEqual([
      "Paragraphe un assez long pour remplir le morceau.",
      "## Titre\n\nParagraphe deux.",
    ]);
  });

  it("groups small blocks up to the target size", () => {
    const doc = ["Un.", "", "Deux.", "", "Trois."].join("\n");

    expect(splitMarkdownBlocks(doc, md, 1500)).toEqual([
      "Un.\n\nDeux.\n\nTrois.",
    ]);
  });
});
