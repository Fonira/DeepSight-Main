/**
 * Découpe un document markdown en morceaux de blocs entiers (titres,
 * paragraphes, listes, tableaux…), pour l'afficher morceau par morceau.
 *
 * Une longue analyse rendue d'un seul bloc bloquait l'écran au montage et
 * redessinait tout le document au moindre changement. Les limites viennent
 * du parseur markdown-it (blocs de premier niveau) : une liste, un tableau
 * ou un bloc de code n'est jamais coupé, et un titre reste avec le bloc qui
 * le suit.
 */

interface BlockToken {
  type: string;
  level: number;
  nesting: number;
  map: [number, number] | null;
}

export interface MarkdownBlockParser {
  parse(src: string, env: object): BlockToken[];
}

/**
 * @param source   document markdown
 * @param parser   instance markdown-it (celle de l'affichage)
 * @param maxChars taille visée d'un morceau ; un bloc plus long reste entier
 */
export function splitMarkdownBlocks(
  source: string,
  parser: MarkdownBlockParser,
  maxChars = 1500,
): string[] {
  if (!source.trim()) return [];
  const lines = source.split("\n");

  const blocks: Array<{ text: string; isHeading: boolean }> = [];
  for (const token of parser.parse(source, {})) {
    // Blocs de premier niveau : jeton ouvrant ou autonome (fence, hr…).
    if (token.level !== 0 || token.nesting === -1 || !token.map) continue;
    const [start, end] = token.map;
    blocks.push({
      // Une liste peut inclure la ligne vide qui la suit.
      text: lines.slice(start, end).join("\n").replace(/\s+$/, ""),
      isHeading: token.type === "heading_open",
    });
  }
  if (blocks.length === 0) return [source];

  const chunks: string[] = [];
  let current: string[] = [];
  let size = 0;
  let endsWithHeading = false;

  for (const block of blocks) {
    if (
      current.length > 0 &&
      size + block.text.length > maxChars &&
      !endsWithHeading
    ) {
      chunks.push(current.join("\n\n"));
      current = [];
      size = 0;
    }
    current.push(block.text);
    size += block.text.length;
    endsWithHeading = block.isHeading;
  }
  if (current.length > 0) chunks.push(current.join("\n\n"));
  return chunks;
}
