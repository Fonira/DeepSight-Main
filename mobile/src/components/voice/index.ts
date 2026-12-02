/**
 * Voice Chat — barrel exports.
 *
 * L'UI chat + voix vit dans la route `/conversation` (app/conversation.tsx,
 * composant `ConversationContent`) ; on y entre depuis la barre « Pose une
 * question » de l'analyse ou la carte « Parler au Tuteur ».
 */
export { useVoiceChat } from "./useVoiceChat";
export { VoiceAnalytics, VoiceAnalyticsEvents } from "./voiceAnalytics";
export { default as VoiceWaveform } from "./VoiceWaveform";
export { default as VoiceTranscript } from "./VoiceTranscript";
export { default as VoiceQuotaBadge } from "./VoiceQuotaBadge";
export { default as VoiceSettings } from "./VoiceSettings";
export { default as VoiceAddonModal } from "./VoiceAddonModal";
