/**
 * Routes partagées de l'app (chat/appel vocal, révision).
 *
 * Le chat d'une vidéo et les appels vocaux vivent dans la route modale
 * `/conversation` (ancien onglet Hub). Les révisions d'une vidéo (flashcards,
 * quiz, dialogue avec le Tuteur) vivent dans `/(tabs)/revise/[id]`.
 */

export type ConversationMode = "chat" | "call";

/** Agents vocaux qu'on peut demander explicitement depuis l'UI. */
export type ConversationAgent = "knowledge_tutor";

export interface ConversationRouteOptions {
  /** `chat` (par défaut) ou `call` (l'appel démarre à l'ouverture). */
  mode?: ConversationMode;
  /** Agent vocal sans vidéo (ex. le Tuteur qui connaît toutes les analyses). */
  agent?: ConversationAgent;
  /** Texte pré-rempli dans la zone de saisie. */
  prefill?: string;
  /** Titre affiché tant que l'analyse n'est pas chargée. */
  title?: string;
}

export function conversationRoute(
  summaryId: string | number | null | undefined,
  options: ConversationRouteOptions = {},
) {
  const params: Record<string, string> = { mode: options.mode ?? "chat" };
  if (summaryId !== null && summaryId !== undefined && summaryId !== "") {
    params.summaryId = String(summaryId);
  }
  if (options.agent) params.agent = options.agent;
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
