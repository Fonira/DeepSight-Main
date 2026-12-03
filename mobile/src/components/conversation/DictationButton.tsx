/**
 * DictationButton — bouton micro des champs de saisie (chat, Tuteur).
 *
 * Toucher pour dicter, toucher à nouveau pour arrêter : le texte transcrit
 * (Mistral AI) s'ajoute au champ sans être envoyé. Pendant l'enregistrement,
 * le bouton devient rouge et affiche la durée ; pendant la transcription, une
 * roue tourne. Voir hooks/useDictation.
 */

import React, { useContext, useEffect, useRef } from "react";
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { Ionicons } from "@expo/vector-icons";

import LanguageContext from "../../contexts/LanguageContext";
import { useTheme } from "../../contexts/ThemeContext";
import { useDictation } from "../../hooks/useDictation";
import { fontFamily, fontSize } from "../../theme/typography";
import { palette } from "../../theme/colors";

export interface DictationButtonProps {
  /** Texte dicté, à ajouter au champ de saisie. */
  onText: (text: string) => void;
  /** Démarre la dictée dès l'affichage (micro de la barre « Pose une question »). */
  autoStart?: boolean;
  disabled?: boolean;
  testID?: string;
}

function formatSeconds(total: number): string {
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${seconds.toString().padStart(2, "0")}`;
}

export const DictationButton: React.FC<DictationButtonProps> = ({
  onText,
  autoStart = false,
  disabled = false,
  testID = "dictation-button",
}) => {
  const { colors } = useTheme();
  // Contexte lu sans exiger le provider (repli en français, ex. dans les tests)
  const language = useContext(LanguageContext);
  const tr = language?.tr ?? ((frText: string) => frText);
  const dictation = useDictation({ onText, tr });

  const autoStartedRef = useRef(false);
  useEffect(() => {
    if (!autoStart || disabled || autoStartedRef.current) return;
    autoStartedRef.current = true;
    void dictation.start();
  }, [autoStart, disabled, dictation]);

  const recording = dictation.state === "recording";
  const transcribing = dictation.state === "transcribing";

  const label = recording
    ? tr("Arrêter la dictée", "Stop dictation")
    : transcribing
      ? tr("Transcription en cours", "Transcribing")
      : tr("Dicter avec ta voix", "Dictate with your voice");

  return (
    <Pressable
      onPress={dictation.toggle}
      disabled={disabled || transcribing}
      hitSlop={6}
      testID={testID}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{
        disabled: disabled || transcribing,
        busy: transcribing,
      }}
      style={[
        styles.button,
        recording ? styles.recording : null,
        {
          backgroundColor: recording ? palette.red : colors.bgElevated,
          opacity: disabled ? 0.4 : 1,
        },
      ]}
    >
      {transcribing ? (
        <ActivityIndicator size="small" color={colors.textSecondary} />
      ) : recording ? (
        <View style={styles.recordingContent}>
          <Ionicons name="stop" size={14} color={palette.white} />
          <Text style={styles.seconds} testID={`${testID}-seconds`}>
            {formatSeconds(dictation.seconds)}
          </Text>
        </View>
      ) : (
        <Ionicons name="mic-outline" size={18} color={colors.textTertiary} />
      )}
    </Pressable>
  );
};

const styles = StyleSheet.create({
  button: {
    minWidth: 36,
    height: 36,
    borderRadius: 18,
    alignItems: "center",
    justifyContent: "center",
  },
  recording: {
    paddingHorizontal: 10,
  },
  recordingContent: {
    flexDirection: "row",
    alignItems: "center",
    gap: 4,
  },
  seconds: {
    color: palette.white,
    fontFamily: fontFamily.bodySemiBold,
    fontSize: fontSize.xs,
  },
});

export default DictationButton;
