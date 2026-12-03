// mobile/src/types/tutor.ts
//
// Le Tuteur mobile — types portés depuis frontend/src/types/tutor.ts.
// Dialogue écrit (useTutor). La voix passe par la dictée (useDictation), qui
// remplit le champ de saisie ; le serveur n'a plus de mode oral.
// TutorPhase simplifié : "idle" | "active" (pas de prompting/deep-session sur mobile).

export type TutorMode = "text";
export type TutorLang = "fr" | "en";

/**
 * Mobile V2 lite : phase simplifiée.
 * - "idle"   : pas de session active
 * - "active" : session démarrée (équivalent de "mini-chat" web)
 */
export type TutorPhase = "idle" | "active";

export interface TutorTurn {
  role: "user" | "assistant";
  content: string;
  timestamp_ms: number;
}

export interface SessionStartRequest {
  concept_term: string;
  concept_def: string;
  summary_id?: number;
  source_video_title?: string;
  mode: TutorMode;
  lang: TutorLang;
}

export interface SessionStartResponse {
  session_id: string;
  first_prompt: string;
}

export interface SessionTurnRequest {
  user_input: string;
}

export interface SessionTurnResponse {
  ai_response: string;
  turn_count: number;
}

export interface SessionEndResponse {
  duration_sec: number;
  turns_count: number;
  source_summary_url: string | null;
  source_video_title: string | null;
}
