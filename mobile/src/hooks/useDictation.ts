/**
 * useDictation — dicter au micro au lieu de taper.
 *
 * Toucher pour commencer, toucher pour arrêter (2 min au plus : arrêt
 * automatique). L'enregistrement part au serveur, qui le fait transcrire par
 * Mistral AI (Voxtral, en France) puis l'efface ; le fichier est aussi effacé
 * du téléphone. Seul le texte revient (`onText`) : il s'ajoute au champ de
 * saisie, sans être envoyé, pour que l'utilisateur puisse le corriger.
 *
 * À la première utilisation, une mention dit où va la voix (RGPD : information
 * au moment de la collecte). iOS : le micro n'est ouvert que pendant
 * l'enregistrement (`allowsRecording` remis à false juste après).
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Linking } from "react-native";
import AsyncStorage from "@react-native-async-storage/async-storage";
import {
  RecordingPresets,
  requestRecordingPermissionsAsync,
  setAudioModeAsync,
  useAudioRecorder,
  type RecordingOptions,
} from "expo-audio";
import { File } from "expo-file-system";

import { dictationApi } from "@/services/api";
import { ApiError } from "@/services/apiErrors";
import { haptics } from "@/utils/haptics";

/** Limite du serveur : 2 minutes par dictée. */
export const MAX_DICTATION_MS = 120_000;
const MIN_DICTATION_MS = 500;
export const DICTATION_NOTICE_KEY = "deepsight_dictation_notice_seen";

// La voix suffit : mono 64 kb/s.
const DICTATION_RECORDING: RecordingOptions = {
  ...RecordingPresets.HIGH_QUALITY,
  numberOfChannels: 1,
  bitRate: 64000,
};

export type DictationState = "idle" | "recording" | "transcribing";

/** Ajoute un texte dicté au brouillon, séparé par une espace. */
export function appendDictation(draft: string, dictated: string): string {
  const text = dictated.trim();
  if (!text) return draft;
  const base = draft.trimEnd();
  return base ? `${base} ${text}` : text;
}

type Tr = (fr: string, en: string) => string;

/** Erreur API → message affiché. */
export function describeDictationError(error: unknown, tr: Tr): string {
  if (error instanceof ApiError) {
    if (error.status === 429 && error.code === "dictation_quota_exceeded") {
      return tr(
        "Tu as atteint les 20 minutes de dictée du jour. Tu peux continuer au clavier.",
        "You've reached today's 20 minutes of dictation. You can keep typing.",
      );
    }
    if (error.status === 429) {
      return tr(
        "Trop de dictées d'affilée. Patiente un instant.",
        "Too many dictations in a row. Wait a moment.",
      );
    }
    if (error.status === 422) {
      return tr(
        "Je n'ai rien entendu. Parle un peu plus près du micro.",
        "I didn't hear anything. Speak a little closer to the microphone.",
      );
    }
    if (error.status === 413) {
      return tr(
        "Dictée trop longue : 2 minutes au maximum.",
        "Dictation too long: 2 minutes at most.",
      );
    }
  }
  return tr(
    "La dictée n'a pas abouti. Vérifie ta connexion et réessaie.",
    "Dictation failed. Check your connection and try again.",
  );
}

async function releaseMicrophone(): Promise<void> {
  await setAudioModeAsync({
    playsInSilentMode: true,
    allowsRecording: false,
    interruptionMode: "mixWithOthers",
  }).catch(() => undefined);
}

function deleteRecording(uri: string | null): void {
  if (!uri) return;
  try {
    new File(uri).delete();
  } catch {
    // Déjà effacé, ou dans le cache que le système vide.
  }
}

export interface UseDictationOptions {
  /** Texte dicté, à ajouter au champ de saisie. */
  onText: (text: string) => void;
  tr: Tr;
}

export function useDictation({ onText, tr }: UseDictationOptions) {
  const recorder = useAudioRecorder(DICTATION_RECORDING);
  const [state, setState] = useState<DictationState>("idle");
  const [seconds, setSeconds] = useState(0);

  const stateRef = useRef<DictationState>("idle");
  const startedAtRef = useRef(0);
  const mountedRef = useRef(true);
  const onTextRef = useRef(onText);
  onTextRef.current = onText;
  const timersRef = useRef<{
    tick: ReturnType<typeof setInterval> | null;
    stop: ReturnType<typeof setTimeout> | null;
  }>({ tick: null, stop: null });

  const go = useCallback((next: DictationState) => {
    stateRef.current = next;
    if (mountedRef.current) setState(next);
  }, []);

  const clearTimers = useCallback(() => {
    const timers = timersRef.current;
    if (timers.tick) clearInterval(timers.tick);
    if (timers.stop) clearTimeout(timers.stop);
    timersRef.current = { tick: null, stop: null };
  }, []);

  const confirmNotice = useCallback(async (): Promise<boolean> => {
    const seen = await AsyncStorage.getItem(DICTATION_NOTICE_KEY).catch(
      () => null,
    );
    if (seen === "1") return true;
    return new Promise<boolean>((resolve) => {
      Alert.alert(
        tr("Dictée", "Dictation"),
        tr(
          "Ta voix est envoyée à nos serveurs en Europe et transcrite en texte par Mistral AI, puis effacée. Seul le texte s'ajoute à ton message, que tu peux corriger avant de l'envoyer.",
          "Your voice is sent to our servers in Europe and turned into text by Mistral AI, then deleted. Only the text is added to your message, which you can edit before sending.",
        ),
        [
          {
            text: tr("Annuler", "Cancel"),
            style: "cancel",
            onPress: () => resolve(false),
          },
          {
            text: tr("Continuer", "Continue"),
            onPress: () => {
              void AsyncStorage.setItem(DICTATION_NOTICE_KEY, "1").catch(
                () => undefined,
              );
              resolve(true);
            },
          },
        ],
        { cancelable: true, onDismiss: () => resolve(false) },
      );
    });
  }, [tr]);

  const stop = useCallback(async () => {
    if (stateRef.current !== "recording") return;
    clearTimers();
    const durationMs = Math.min(
      Date.now() - startedAtRef.current,
      MAX_DICTATION_MS,
    );
    go("transcribing");
    let uri: string | null = null;
    try {
      await recorder.stop();
      uri = recorder.uri;
    } catch {
      uri = null;
    }
    await releaseMicrophone();
    if (!uri || durationMs < MIN_DICTATION_MS) {
      deleteRecording(uri);
      go("idle");
      return;
    }
    try {
      const audio = await new File(uri).base64();
      deleteRecording(uri);
      const result = await dictationApi.transcribe({
        audio_b64: audio,
        mime: "audio/mp4",
        duration_ms: durationMs,
      });
      const text = (result.text ?? "").trim();
      if (mountedRef.current && text) {
        void haptics.light();
        onTextRef.current(text);
      }
    } catch (error) {
      deleteRecording(uri);
      if (mountedRef.current) {
        Alert.alert(
          tr("Dictée", "Dictation"),
          describeDictationError(error, tr),
        );
      }
    } finally {
      go("idle");
    }
  }, [clearTimers, go, recorder, tr]);

  const start = useCallback(async () => {
    if (stateRef.current !== "idle") return;
    if (!(await confirmNotice())) return;
    const permission = await requestRecordingPermissionsAsync().catch(() => ({
      granted: false,
    }));
    if (!permission.granted) {
      Alert.alert(
        tr("Micro désactivé", "Microphone off"),
        tr(
          "Autorise le micro dans les réglages du téléphone pour dicter.",
          "Allow the microphone in your phone's settings to dictate.",
        ),
        [
          { text: tr("Plus tard", "Later"), style: "cancel" },
          {
            text: tr("Ouvrir les réglages", "Open settings"),
            onPress: () => void Linking.openSettings(),
          },
        ],
      );
      return;
    }
    try {
      await setAudioModeAsync({
        playsInSilentMode: true,
        allowsRecording: true,
        interruptionMode: "doNotMix",
      });
      await recorder.prepareToRecordAsync();
      recorder.record();
      startedAtRef.current = Date.now();
      if (mountedRef.current) setSeconds(0);
      go("recording");
      void haptics.medium();
      timersRef.current.tick = setInterval(() => {
        if (mountedRef.current) {
          setSeconds(Math.floor((Date.now() - startedAtRef.current) / 1000));
        }
      }, 250);
      timersRef.current.stop = setTimeout(() => {
        void stop();
      }, MAX_DICTATION_MS);
    } catch {
      clearTimers();
      await releaseMicrophone();
      go("idle");
      if (mountedRef.current) {
        Alert.alert(
          tr("Dictée", "Dictation"),
          tr(
            "Le micro n'a pas démarré. Réessaie.",
            "The microphone didn't start. Try again.",
          ),
        );
      }
    }
  }, [clearTimers, confirmNotice, go, recorder, stop, tr]);

  const toggle = useCallback(() => {
    if (stateRef.current === "recording") void stop();
    else if (stateRef.current === "idle") void start();
  }, [start, stop]);

  // Écran quitté pendant l'enregistrement : micro coupé, fichier effacé.
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      clearTimers();
      if (stateRef.current === "recording") {
        void recorder
          .stop()
          .then(() => deleteRecording(recorder.uri))
          .catch(() => undefined)
          .finally(() => void releaseMicrophone());
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return { state, seconds, start, stop, toggle };
}
