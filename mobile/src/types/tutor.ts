// mobile/src/types/tutor.ts
//
// Le Tuteur mobile — types portés depuis frontend/src/types/tutor.ts.
// Mode "text" : dialogue écrit (useTutor). Mode "voice" : révision orale tour par
// tour (VoiceTutorSession) — réponse enregistrée, transcrite par le serveur,
// réplique lue avec la voix ElevenLabs (audio_url en data URL MP3).
// TutorPhase simplifié : "idle" | "active" (pas de prompting/deep-session sur mobile).

export type TutorMode = "text" | "voice";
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
  /** Mode voice : la question lue (data URL MP3) ; null en mode text. */
  audio_url: string | null;
}

export interface SessionTurnRequest {
  user_input?: string;
  /** Mode voice : la réponse enregistrée, en base64 (90 s au plus). */
  audio_blob_b64?: string;
  /** Type de l'enregistrement (audio/mp4 pour le .m4a d'expo-audio). */
  audio_mime?: string;
  audio_duration_ms?: number;
}

export interface SessionTurnResponse {
  ai_response: string;
  audio_url: string | null;
  turn_count: number;
  /** Mode voice : ce que le Tuteur a compris de la réponse orale. */
  user_transcript?: string | null;
}

export interface SessionEndResponse {
  duration_sec: number;
  turns_count: number;
  source_summary_url: string | null;
  source_video_title: string | null;
}
