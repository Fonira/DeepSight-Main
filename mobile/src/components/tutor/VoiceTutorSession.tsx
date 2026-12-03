// mobile/src/components/tutor/VoiceTutorSession.tsx
//
// Réviser une vidéo à l'oral avec le Tuteur, tour par tour.
//
// Le Tuteur pose une question avec sa voix ElevenLabs (MP3 lu par
// expo-audio). Deux gros boutons à maintenir :
// - « ×2 » : sa voix passe en vitesse ×2 sans devenir aiguë (correction de
//   hauteur), et revient en ×1 au relâchement ;
// - « Répondre » : le Tuteur se tait et ta réponse est enregistrée ; au
//   relâchement, elle part au serveur (transcription Voxtral), qui corrige
//   et enchaîne sur la question suivante.
//
// iOS : enregistrer impose la catégorie audio playAndRecord, qui envoie le
// son vers l'écouteur. Le micro n'est donc ouvert que pendant l'appui, et on
// repasse en lecture seule (haut-parleur) avant chaque réplique du Tuteur.

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  View,
  Text,
  Pressable,
  ScrollView,
  StyleSheet,
  ActivityIndicator,
  Linking,
} from "react-native";
import { Ionicons } from "@expo/vector-icons";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import {
  useAudioPlayer,
  useAudioPlayerStatus,
  useAudioRecorder,
  RecordingPresets,
  requestRecordingPermissionsAsync,
  setAudioModeAsync,
  type RecordingOptions,
} from "expo-audio";
import { File, Paths } from "expo-file-system";

import { useTheme } from "@/contexts/ThemeContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { tutorApi } from "@/services/api";
import { ApiError } from "@/services/apiErrors";
import { haptics } from "@/utils/haptics";
import { sp, borderRadius } from "@/theme/spacing";
import { fontFamily, fontSize } from "@/theme/typography";
import { palette } from "@/theme/colors";

/** Voix du Tuteur pendant l'appui sur « ×2 ». */
export const FAST_RATE = 2;
/** Réponse orale : 90 s au plus (limite du serveur), 0,5 s au moins. */
export const MAX_ANSWER_MS = 90_000;
const MIN_ANSWER_MS = 500;

// La voix suffit : mono 64 kb/s, deux fois plus léger à envoyer que le préréglage.
const ANSWER_RECORDING: RecordingOptions = {
  ...RecordingPresets.HIGH_QUALITY,
  numberOfChannels: 1,
  bitRate: 64000,
};

type Phase =
  | "starting" // la session démarre, première question en préparation
  | "speaking" // le Tuteur parle
  | "listening" // à toi de répondre
  | "recording" // micro ouvert, doigt sur « Répondre »
  | "thinking" // réponse envoyée, le Tuteur prépare la suite
  | "ended" // session terminée (durée max, minutes épuisées)
  | "failed"; // la session n'a pas pu démarrer

type ProblemKind = "quota" | "plan" | "mic" | "network" | "ended" | "hint";

interface Problem {
  kind: ProblemKind;
  message: string;
}

interface Line {
  id: string;
  role: "tutor" | "user";
  text: string;
  pending?: boolean;
}

type Tr = (fr: string, en: string) => string;

/** Erreur API → message affiché (et ce qu'on peut proposer ensuite). */
export function describeTutorError(error: unknown, tr: Tr): Problem {
  if (error instanceof ApiError) {
    if (error.status === 429 && error.code === "voice_quota_exceeded") {
      return {
        kind: "quota",
        message: tr(
          "Tes minutes vocales du mois sont épuisées.",
          "You've used all your voice minutes this month.",
        ),
      };
    }
    if (error.status === 403) {
      return {
        kind: "plan",
        message: tr(
          "Le Tuteur oral est inclus dans les offres Pro et Expert.",
          "The spoken Tutor is included in the Pro and Expert plans.",
        ),
      };
    }
    if (error.status === 422 || error.status === 502) {
      return {
        kind: "hint",
        message: tr(
          "Je n'ai pas compris ta réponse. Maintiens le bouton et réessaie.",
          "I didn't catch your answer. Hold the button and try again.",
        ),
      };
    }
    if (error.status === 413) {
      return {
        kind: "hint",
        message: tr(
          "Réponse trop longue : 90 secondes au maximum.",
          "Answer too long: 90 seconds at most.",
        ),
      };
    }
    if (error.status === 409 || error.status === 404) {
      return {
        kind: "ended",
        message: tr(
          "Cette révision est terminée. Relance-en une pour continuer.",
          "This revision session is over. Start a new one to continue.",
        ),
      };
    }
    if (error.status === 0) {
      return {
        kind: "network",
        message: tr(
          "Pas de connexion. Vérifie ton réseau et réessaie.",
          "No connection. Check your network and try again.",
        ),
      };
    }
  }
  return {
    kind: "network",
    message: tr(
      "Le Tuteur ne répond pas. Réessaie dans un instant.",
      "The Tutor isn't responding. Try again in a moment.",
    ),
  };
}

const formatSeconds = (seconds: number): string =>
  `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

interface VoiceTutorSessionProps {
  summaryId: number;
  videoTitle: string;
  onClose: () => void;
  onUpgrade: () => void;
}

export const VoiceTutorSession: React.FC<VoiceTutorSessionProps> = ({
  summaryId,
  videoTitle,
  onClose,
  onUpgrade,
}) => {
  const { colors } = useTheme();
  const { tr, language } = useLanguage();
  const insets = useSafeAreaInsets();

  const player = useAudioPlayer(null);
  const status = useAudioPlayerStatus(player);
  const recorder = useAudioRecorder(ANSWER_RECORDING);

  const [phase, setPhase] = useState<Phase>("starting");
  const [lines, setLines] = useState<Line[]>([]);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [fast, setFast] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);

  const phaseRef = useRef<Phase>("starting");
  const sessionIdRef = useRef<string | null>(null);
  const fastRef = useRef(false);
  const holdingTalkRef = useRef(false);
  const recordingRef = useRef(false);
  const recordStartRef = useRef(0);
  const timersRef = useRef<{
    tick: ReturnType<typeof setInterval> | null;
    stop: ReturnType<typeof setTimeout> | null;
  }>({ tick: null, stop: null });
  const voiceFileRef = useRef<File | null>(null);
  const mountedRef = useRef(true);
  const scrollRef = useRef<ScrollView>(null);
  const lineSeq = useRef(0);

  const go = useCallback((next: Phase) => {
    phaseRef.current = next;
    setPhase(next);
  }, []);

  const nextLineId = () => {
    lineSeq.current += 1;
    return `line-${lineSeq.current}`;
  };

  // Lecture seule, haut-parleur ; coupe la musique pendant la révision.
  const speakerMode = useCallback(async () => {
    try {
      await setAudioModeAsync({
        playsInSilentMode: true,
        allowsRecording: false,
        interruptionMode: "doNotMix",
      });
    } catch {
      // Mode audio inchangé : la lecture marche quand même.
    }
  }, []);

  const dropVoiceFile = useCallback(() => {
    const file = voiceFileRef.current;
    voiceFileRef.current = null;
    if (!file) return;
    try {
      file.delete();
    } catch {
      // Fichier de cache : le système le nettoiera.
    }
  }, []);

  const clearTimers = useCallback(() => {
    const timers = timersRef.current;
    if (timers.tick) clearInterval(timers.tick);
    if (timers.stop) clearTimeout(timers.stop);
    timers.tick = null;
    timers.stop = null;
  }, []);

  /** Lit une réplique du Tuteur (data URL MP3), à ×2 si le bouton est tenu. */
  const speak = useCallback(
    async (audioUrl: string | null | undefined) => {
      let uri: string | null = null;
      try {
        if (audioUrl?.startsWith("data:")) {
          const base64 = audioUrl.slice(audioUrl.indexOf(",") + 1);
          if (base64) {
            dropVoiceFile();
            const file = new File(Paths.cache, `tutor_voice_${Date.now()}.mp3`);
            file.create({ overwrite: true });
            file.write(base64, { encoding: "base64" });
            voiceFileRef.current = file;
            uri = file.uri;
          }
        } else if (audioUrl?.startsWith("http")) {
          uri = audioUrl;
        }
      } catch {
        uri = null;
      }
      if (!uri) {
        // Pas de voix (synthèse indisponible) : la réplique reste écrite.
        if (mountedRef.current) go("listening");
        return;
      }
      await speakerMode();
      if (!mountedRef.current) return;
      try {
        player.replace({ uri });
        // Après replace : la correction de hauteur s'applique au nouvel extrait.
        player.setPlaybackRate(fastRef.current ? FAST_RATE : 1, "high");
        player.play();
        go("speaking");
      } catch {
        go("listening");
      }
    },
    [dropVoiceFile, go, player, speakerMode],
  );

  // Fin de la réplique : à l'utilisateur de répondre.
  useEffect(() => {
    if (status.didJustFinish && phaseRef.current === "speaking") {
      go("listening");
    }
  }, [status.didJustFinish, go]);

  const start = useCallback(async () => {
    setProblem(null);
    go("starting");
    const permission = await requestRecordingPermissionsAsync().catch(
      () => null,
    );
    if (!mountedRef.current) return;
    if (!permission?.granted) {
      setProblem({
        kind: "mic",
        message: tr(
          "Autorise le micro pour répondre au Tuteur à voix haute.",
          "Allow the microphone to answer the Tutor out loud.",
        ),
      });
      go("failed");
      return;
    }
    try {
      const response = await tutorApi.sessionStart({
        concept_term: videoTitle,
        concept_def: videoTitle,
        summary_id: summaryId,
        source_video_title: videoTitle,
        mode: "voice",
        lang: language === "en" ? "en" : "fr",
      });
      if (!mountedRef.current) {
        void tutorApi.sessionEnd(response.session_id).catch(() => undefined);
        return;
      }
      sessionIdRef.current = response.session_id;
      setLines([
        { id: nextLineId(), role: "tutor", text: response.first_prompt },
      ]);
      await speak(response.audio_url);
    } catch (error) {
      if (!mountedRef.current) return;
      setProblem(describeTutorError(error, tr));
      go("failed");
    }
  }, [go, language, speak, summaryId, tr, videoTitle]);

  // Démarrage unique au montage.
  const startedRef = useRef(false);
  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;
    void start();
  }, [start]);

  // Démontage : micro coupé, session terminée (best effort), son rendu aux
  // autres apps.
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      clearTimers();
      try {
        player.pause();
      } catch {
        // Lecteur déjà libéré par useAudioPlayer.
      }
      if (recordingRef.current) {
        recordingRef.current = false;
        try {
          void recorder.stop().catch(() => undefined);
        } catch {
          // Enregistreur déjà libéré.
        }
      }
      dropVoiceFile();
      const sessionId = sessionIdRef.current;
      sessionIdRef.current = null;
      if (sessionId) void tutorApi.sessionEnd(sessionId).catch(() => undefined);
      void setAudioModeAsync({
        playsInSilentMode: true,
        allowsRecording: false,
        interruptionMode: "mixWithOthers",
      }).catch(() => undefined);
    };
    // Une seule fois : les objets audio sont stables pour la vie de l'écran.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ── ×2 ─────────────────────────────────────────────────────────────────
  const setSpeed = useCallback(
    (on: boolean) => {
      fastRef.current = on;
      setFast(on);
      try {
        player.setPlaybackRate(on ? FAST_RATE : 1, "high");
      } catch {
        // Lecteur indisponible : rien à accélérer.
      }
      if (on) void haptics.selection();
    },
    [player],
  );

  // ── Répondre ───────────────────────────────────────────────────────────
  const sendAnswer = useCallback(async () => {
    holdingTalkRef.current = false;
    if (!recordingRef.current) return;
    recordingRef.current = false;
    clearTimers();
    const durationMs = Math.min(
      Date.now() - recordStartRef.current,
      MAX_ANSWER_MS,
    );
    let uri: string | null = null;
    try {
      await recorder.stop();
      uri = recorder.uri;
    } catch {
      uri = null;
    }
    await speakerMode();
    if (!mountedRef.current) return;

    if (!uri || durationMs < MIN_ANSWER_MS) {
      setProblem({
        kind: "hint",
        message: tr(
          "Garde le doigt sur « Répondre » pendant que tu parles, puis relâche.",
          "Keep your finger on “Answer” while you talk, then let go.",
        ),
      });
      go("listening");
      return;
    }
    const sessionId = sessionIdRef.current;
    if (!sessionId) {
      go("listening");
      return;
    }

    go("thinking");
    let audioBase64 = "";
    try {
      const file = new File(uri);
      audioBase64 = await file.base64();
      try {
        file.delete();
      } catch {
        // Fichier de cache.
      }
    } catch {
      audioBase64 = "";
    }
    if (!mountedRef.current) return;
    if (!audioBase64) {
      setProblem({
        kind: "hint",
        message: tr(
          "L'enregistrement n'a pas marché. Réessaie.",
          "The recording didn't work. Try again.",
        ),
      });
      go("listening");
      return;
    }

    const pendingId = nextLineId();
    setLines((previous) => [
      ...previous,
      { id: pendingId, role: "user", text: "…", pending: true },
    ]);
    try {
      const response = await tutorApi.sessionTurn(sessionId, {
        audio_blob_b64: audioBase64,
        audio_mime: "audio/mp4",
        audio_duration_ms: durationMs,
      });
      if (!mountedRef.current) return;
      const spoken =
        response.user_transcript?.trim() ||
        tr("(réponse orale)", "(spoken answer)");
      setLines((previous) => [
        ...previous.map((line) =>
          line.id === pendingId
            ? { ...line, text: spoken, pending: false }
            : line,
        ),
        { id: nextLineId(), role: "tutor", text: response.ai_response },
      ]);
      await speak(response.audio_url);
    } catch (error) {
      if (!mountedRef.current) return;
      setLines((previous) => previous.filter((line) => line.id !== pendingId));
      const next = describeTutorError(error, tr);
      setProblem(next);
      go(
        next.kind === "quota" || next.kind === "ended" ? "ended" : "listening",
      );
    }
  }, [clearTimers, go, recorder, speak, speakerMode, tr]);

  const startAnswer = useCallback(async () => {
    const current = phaseRef.current;
    if (current !== "speaking" && current !== "listening") return;
    holdingTalkRef.current = true;
    setProblem(null);
    // Le Tuteur se tait dès qu'on prend la parole.
    try {
      player.pause();
    } catch {
      // Rien à couper.
    }
    go("listening");
    try {
      const permission = await requestRecordingPermissionsAsync();
      if (!permission.granted) {
        holdingTalkRef.current = false;
        setProblem({
          kind: "mic",
          message: tr(
            "Autorise le micro pour répondre au Tuteur à voix haute.",
            "Allow the microphone to answer the Tutor out loud.",
          ),
        });
        return;
      }
      await setAudioModeAsync({
        playsInSilentMode: true,
        allowsRecording: true,
        interruptionMode: "doNotMix",
      });
      await recorder.prepareToRecordAsync();
      if (!holdingTalkRef.current || !mountedRef.current) {
        // Relâché avant que le micro soit prêt.
        await speakerMode();
        if (mountedRef.current) {
          setProblem({
            kind: "hint",
            message: tr(
              "Garde le doigt sur « Répondre » pendant que tu parles, puis relâche.",
              "Keep your finger on “Answer” while you talk, then let go.",
            ),
          });
        }
        return;
      }
      recorder.record();
      recordingRef.current = true;
      recordStartRef.current = Date.now();
      setRecordSeconds(0);
      timersRef.current.tick = setInterval(() => {
        setRecordSeconds(
          Math.floor((Date.now() - recordStartRef.current) / 1000),
        );
      }, 250);
      // 90 s : la réponse part toute seule.
      timersRef.current.stop = setTimeout(() => {
        void sendAnswer();
      }, MAX_ANSWER_MS);
      void haptics.medium();
      go("recording");
    } catch {
      holdingTalkRef.current = false;
      recordingRef.current = false;
      await speakerMode();
      if (mountedRef.current) {
        setProblem({
          kind: "hint",
          message: tr(
            "Le micro n'a pas démarré. Réessaie.",
            "The microphone didn't start. Try again.",
          ),
        });
      }
    }
  }, [go, player, recorder, sendAnswer, speakerMode, tr]);

  const finish = useCallback(() => {
    const sessionId = sessionIdRef.current;
    sessionIdRef.current = null;
    if (sessionId) void tutorApi.sessionEnd(sessionId).catch(() => undefined);
    onClose();
  }, [onClose]);

  // ── Rendu ──────────────────────────────────────────────────────────────
  const canAnswer = phase === "speaking" || phase === "listening";
  const isRecording = phase === "recording";
  const sessionOver = phase === "ended" || phase === "failed";

  const statusText = (() => {
    switch (phase) {
      case "starting":
        return tr("Le Tuteur prépare sa question…", "The Tutor is preparing…");
      case "speaking":
        return fast
          ? tr("Le Tuteur parle (×2)", "The Tutor is speaking (×2)")
          : tr("Le Tuteur parle…", "The Tutor is speaking…");
      case "listening":
        return tr(
          "À toi : maintiens « Répondre » et parle",
          "Your turn: hold “Answer” and speak",
        );
      case "recording":
        return tr(
          `Je t'écoute… ${formatSeconds(recordSeconds)} / 1:30`,
          `Listening… ${formatSeconds(recordSeconds)} / 1:30`,
        );
      case "thinking":
        return tr("Le Tuteur réfléchit…", "The Tutor is thinking…");
      default:
        return tr("Révision terminée", "Revision over");
    }
  })();

  return (
    <View
      style={[
        styles.root,
        {
          backgroundColor: colors.bgPrimary,
          paddingTop: insets.top + sp.sm,
          paddingBottom: insets.bottom + sp.md,
        },
      ]}
      testID="voice-tutor-session"
    >
      <View style={styles.topBar}>
        <Pressable
          onPress={finish}
          hitSlop={12}
          style={styles.iconBtn}
          accessibilityRole="button"
          accessibilityLabel={tr("Fermer la révision", "Close the revision")}
          testID="voice-tutor-close"
        >
          <Ionicons name="close" size={26} color={colors.textPrimary} />
        </Pressable>
        <View style={styles.titleBlock}>
          <Text style={[styles.title, { color: colors.textPrimary }]}>
            {tr("Réviser à l'oral", "Revise out loud")}
          </Text>
          <Text
            style={[styles.subtitle, { color: colors.textTertiary }]}
            numberOfLines={1}
          >
            {videoTitle}
          </Text>
        </View>
        <Pressable
          onPress={finish}
          hitSlop={8}
          style={[styles.endBtn, { borderColor: colors.border }]}
          accessibilityRole="button"
          testID="voice-tutor-end"
        >
          <Text style={[styles.endBtnText, { color: colors.textSecondary }]}>
            {tr("Terminer", "Finish")}
          </Text>
        </Pressable>
      </View>

      <ScrollView
        ref={scrollRef}
        style={styles.transcript}
        contentContainerStyle={styles.transcriptContent}
        onContentSizeChange={() =>
          scrollRef.current?.scrollToEnd({ animated: true })
        }
        showsVerticalScrollIndicator={false}
      >
        {phase === "starting" && lines.length === 0 ? (
          <ActivityIndicator color={palette.gold} style={styles.loader} />
        ) : null}
        {lines.map((line) => (
          <View
            key={line.id}
            style={[
              styles.bubble,
              line.role === "tutor"
                ? [
                    styles.tutorBubble,
                    {
                      backgroundColor: colors.bgElevated,
                      borderColor: colors.border,
                    },
                  ]
                : [styles.userBubble, { backgroundColor: palette.gold + "26" }],
            ]}
          >
            <Text
              style={[
                styles.bubbleText,
                {
                  color: line.pending
                    ? colors.textTertiary
                    : colors.textPrimary,
                },
              ]}
            >
              {line.text}
            </Text>
          </View>
        ))}
      </ScrollView>

      <View style={styles.statusRow} testID="voice-tutor-status">
        {phase === "thinking" || phase === "starting" ? (
          <ActivityIndicator size="small" color={palette.gold} />
        ) : (
          <Ionicons
            name={
              isRecording
                ? "radio-button-on"
                : phase === "speaking"
                  ? "volume-high"
                  : sessionOver
                    ? "checkmark-circle-outline"
                    : "mic-outline"
            }
            size={18}
            color={isRecording ? palette.red : palette.gold}
          />
        )}
        <Text style={[styles.statusText, { color: colors.textSecondary }]}>
          {statusText}
        </Text>
      </View>

      {problem ? (
        <View
          style={[
            styles.problem,
            { backgroundColor: colors.bgElevated, borderColor: colors.border },
          ]}
          testID="voice-tutor-problem"
        >
          <Text style={[styles.problemText, { color: colors.textPrimary }]}>
            {problem.message}
          </Text>
          {problem.kind === "quota" || problem.kind === "plan" ? (
            <Pressable
              onPress={onUpgrade}
              style={[styles.problemBtn, { backgroundColor: palette.gold }]}
              accessibilityRole="button"
              testID="voice-tutor-upgrade"
            >
              <Text style={styles.problemBtnText}>
                {tr("Voir les offres", "See plans")}
              </Text>
            </Pressable>
          ) : null}
          {problem.kind === "mic" ? (
            <Pressable
              onPress={() => void Linking.openSettings()}
              style={[styles.problemBtn, { backgroundColor: palette.gold }]}
              accessibilityRole="button"
              testID="voice-tutor-settings"
            >
              <Text style={styles.problemBtnText}>
                {tr("Ouvrir les réglages", "Open settings")}
              </Text>
            </Pressable>
          ) : null}
          {phase === "failed" && problem.kind === "network" ? (
            <Pressable
              onPress={() => void start()}
              style={[styles.problemBtn, { backgroundColor: palette.gold }]}
              accessibilityRole="button"
              testID="voice-tutor-retry"
            >
              <Text style={styles.problemBtnText}>
                {tr("Réessayer", "Try again")}
              </Text>
            </Pressable>
          ) : null}
        </View>
      ) : null}

      <View style={styles.controls}>
        <Pressable
          onPressIn={() => setSpeed(true)}
          onPressOut={() => setSpeed(false)}
          disabled={sessionOver}
          style={[
            styles.bigBtn,
            {
              backgroundColor: fast ? palette.gold : colors.bgElevated,
              borderColor: palette.gold,
              opacity: sessionOver ? 0.4 : phase === "speaking" ? 1 : 0.7,
            },
          ]}
          accessibilityRole="button"
          accessibilityLabel={tr(
            "Maintenir pour écouter le Tuteur en vitesse ×2",
            "Hold to hear the Tutor at ×2 speed",
          )}
          testID="voice-tutor-fast"
        >
          <Ionicons
            name="play-forward"
            size={34}
            color={fast ? "#ffffff" : palette.gold}
          />
          <Text
            style={[
              styles.bigBtnTitle,
              { color: fast ? "#ffffff" : colors.textPrimary },
            ]}
          >
            ×2
          </Text>
          <Text
            style={[
              styles.bigBtnHint,
              { color: fast ? "#ffffff" : colors.textTertiary },
            ]}
          >
            {fast ? tr("Vitesse ×2", "Speed ×2") : tr("Maintiens", "Hold")}
          </Text>
        </Pressable>

        <Pressable
          onPressIn={() => void startAnswer()}
          onPressOut={() => void sendAnswer()}
          disabled={!canAnswer && !isRecording}
          style={[
            styles.bigBtn,
            styles.talkBtn,
            {
              backgroundColor: isRecording ? palette.red : palette.gold,
              borderColor: isRecording ? palette.red : palette.gold,
              opacity: canAnswer || isRecording ? 1 : 0.4,
            },
          ]}
          accessibilityRole="button"
          accessibilityLabel={tr(
            "Maintenir pour répondre au Tuteur",
            "Hold to answer the Tutor",
          )}
          testID="voice-tutor-talk"
        >
          <Ionicons
            name={isRecording ? "mic" : "mic-outline"}
            size={38}
            color="#ffffff"
          />
          <Text style={[styles.bigBtnTitle, { color: "#ffffff" }]}>
            {isRecording
              ? tr("Relâche pour envoyer", "Let go to send")
              : tr("Répondre", "Answer")}
          </Text>
          <Text style={[styles.bigBtnHint, { color: "#ffffffCC" }]}>
            {isRecording
              ? formatSeconds(recordSeconds)
              : tr("Maintiens et parle", "Hold and speak")}
          </Text>
        </Pressable>
      </View>
    </View>
  );
};

const styles = StyleSheet.create({
  root: {
    flex: 1,
  },
  topBar: {
    flexDirection: "row",
    alignItems: "center",
    gap: sp.sm,
    paddingHorizontal: sp.md,
    paddingBottom: sp.sm,
  },
  iconBtn: {
    width: 40,
    height: 40,
    alignItems: "center",
    justifyContent: "center",
  },
  titleBlock: {
    flex: 1,
  },
  title: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.base,
  },
  subtitle: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
  },
  endBtn: {
    paddingHorizontal: sp.md,
    paddingVertical: sp.xs + 2,
    borderRadius: borderRadius.full,
    borderWidth: 1,
  },
  endBtnText: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
  },
  transcript: {
    flex: 1,
  },
  transcriptContent: {
    paddingHorizontal: sp.lg,
    paddingVertical: sp.md,
    gap: sp.md,
  },
  loader: {
    marginTop: sp["3xl"],
  },
  bubble: {
    maxWidth: "88%",
    paddingHorizontal: sp.lg,
    paddingVertical: sp.md,
    borderRadius: borderRadius.lg,
  },
  tutorBubble: {
    alignSelf: "flex-start",
    borderWidth: 1,
  },
  userBubble: {
    alignSelf: "flex-end",
  },
  bubbleText: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.base,
    lineHeight: 23,
  },
  statusRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: sp.sm,
    paddingHorizontal: sp.lg,
    paddingVertical: sp.sm,
  },
  statusText: {
    fontFamily: fontFamily.bodyMedium,
    fontSize: fontSize.sm,
    textAlign: "center",
  },
  problem: {
    marginHorizontal: sp.lg,
    marginBottom: sp.sm,
    padding: sp.md,
    borderRadius: borderRadius.lg,
    borderWidth: 1,
    gap: sp.sm,
    alignItems: "center",
  },
  problemText: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.sm,
    textAlign: "center",
  },
  problemBtn: {
    paddingHorizontal: sp.xl,
    paddingVertical: sp.sm,
    borderRadius: borderRadius.full,
  },
  problemBtnText: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.sm,
    color: "#ffffff",
  },
  controls: {
    flexDirection: "row",
    gap: sp.md,
    paddingHorizontal: sp.lg,
    paddingTop: sp.sm,
  },
  bigBtn: {
    flex: 1,
    minHeight: 136,
    borderRadius: 24,
    borderWidth: 2,
    alignItems: "center",
    justifyContent: "center",
    gap: 2,
    paddingHorizontal: sp.sm,
  },
  talkBtn: {
    flex: 1.4,
  },
  bigBtnTitle: {
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.lg,
    textAlign: "center",
  },
  bigBtnHint: {
    fontFamily: fontFamily.body,
    fontSize: fontSize.xs,
    textAlign: "center",
  },
});

export default VoiceTutorSession;
