/**
 * Routes partagées de l'app (chat, révision).
 *
 * Le chat d'une vidéo vit dans la route modale `/conversation` (ancien onglet
 * Hub) ; le micro y dicte les questions. Les révisions d'une vidéo
 * (flashcards, quiz, dialogue avec le Tuteur) vivent dans `/(tabs)/revise/[id]`.
 */

export interface ConversationRouteOptions {
  /** Lance la dictée à l'ouverture (micro de la barre « Pose une question »). */
  dictate?: boolean;
  /** Texte pré-rempli dans la zone de saisie. */
  prefill?: string;
  /** Titre affiché tant que l'analyse n'est pas chargée. */
  title?: string;
}

export function conversationRoute(
  summaryId: string | number | null | undefined,
  options: ConversationRouteOptions = {},
) {
  const params: Record<string, string> = {};
  if (summaryId !== null && summaryId !== undefined && summaryId !== "") {
    params.summaryId = String(summaryId);
  }
  if (options.dictate) params.dictate = "1";
  if (options.prefill) params.prefill = options.prefill;
  if (options.title) params.title = options.title;
  return { pathname: "/conversation" as const, params };
}

export type ReviseMode = "flashcards" | "quiz" | "dialogue";

export function reviseRoute(summaryId: string | number, mode?: ReviseMode) {
  const params: Record<string, string> = { id: String(summaryId) };
  if (mode) params.mode = mode;
  return { pathname: "/(tabs)/revise/[id]" as const, params };
}
